"""Requirement reader agent (reader v2, 2026-12-14).

One model read per posting returns a list of requirements, each with the exact quote from the posting, required or
preferred as the posting words it, a taxonomy tag when one fits (otherwise a short free label with a category, so any
function can be read), and years or level when stated. Code then checks every quote against the posting text and drops
requirements whose quote is not there. When too many quotes fail, one more read runs on the agent's escalation model
(llm.complete_json_checked). The result is stored on the posting (Posting.requirements) with the reader version and the
text fingerprint, so a posting is read once and re-read only when its text or the reader version changes.

The instruction prefix (rules + taxonomy) is the cached system block and is identical for every posting; only the
posting text (and optional labeled examples) varies. Each call writes a usage_log row (llm.create).

Without an API key, a keyword reader builds the same structure from the posting's lines (offline mode)."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..importer import check_cluster
from ..llm import BudgetExceeded, llm_available
from ..models import Posting
from ..taxonomy import LEVELS, TAGS, infer_level, is_requirement_tag, keyword_tags

READER_VERSION = 2  # bump when the prompt or validation changes: every posting is re-read once
EXAMPLES = 2
# Judgment: a read whose quotes fail more often than this share is re-read on the escalation model.
MAX_DROP_SHARE = 0.25
# Judgment: a quote shorter than this many characters is too short to locate a requirement and is dropped.
MIN_QUOTE_CHARS = 8
CATEGORIES = ("commercial", "engineering", "product", "design", "data", "marketing", "finance", "legal", "operations",
              "people", "management", "education", "language", "domain", "experience", "credential", "other")
SCOPES = ("global", "regional", "na", "country", "unknown")
CLUSTERS = ("Partnerships", "Ad Sales", "Sales Leadership", "Growth", "Rev Strategy", "GM / Business Lead", "Other")
GROUP_CATEGORY = {"function": "commercial", "skill": "commercial", "management": "management", "education": "education",
                  "domain": "domain", "geography": "commercial", "segment": "commercial"}


def _taxonomy_lines() -> str:
    return "\n".join(f"- {t.key}: {t.label}" for t in TAGS.values()
                     if t.group not in ("geography", "segment") and is_requirement_tag(t.key))


# Identical for every posting so the prompt cache applies (llm.create marks the system block as cacheable).
READER_SYSTEM = f"""You read one job posting and list what it asks of a candidate.

Rules:
- One entry per distinct requirement the posting states: experience, skills, education, credentials, languages,
  domain knowledge, people management, travel or location duties the candidate must accept. Look in qualification,
  "about you", "what you bring" and requirement sections, and in responsibilities only where they say the person must
  already have something. Do not turn duties, company descriptions or benefits into requirements.
- quote: copy the posting's own words exactly, 3 to 40 words, no changes, no ellipses, no added words. A quote that is
  not in the posting is discarded.
- kind: "preferred" when the posting words it as preferred, nice to have, a plus, bonus, ideally, or lists it under
  such a heading; otherwise "required".
- tag: one key from the taxonomy below when the requirement clearly is that item; otherwise null.
- label: a short plain name for the requirement, 2 to 6 words (always fill it, also when a tag is set).
- category: one of {", ".join(CATEGORIES)}.
- years: integer years when this requirement states them, else null. level: a level word when it states one, else null.
- min_level: the lowest level the posting states or its title implies, one of: {", ".join(LEVELS)}.
- role_cluster: one of {", ".join(CLUSTERS)}.
- scope: one of {", ".join(SCOPES)} (country = one country only).
- years_required: the overall years of experience the posting asks for, else null.
- authorization: exact quotes about work authorization, visa sponsorship or citizenship; no_sponsorship = true only
  when the posting says it will not sponsor.
- region_quote: exact quote that states the country or region the role covers, else "".

Taxonomy (tag keys):
{_taxonomy_lines()}

Return JSON only:
{{"requirements": [{{"quote": "", "kind": "required", "tag": null, "label": "", "category": "", "years": null,
"level": null}}], "min_level": "", "role_cluster": "", "scope": "", "years_required": null, "no_sponsorship": false,
"authorization": [""], "region_quote": ""}}"""


# --------------------------------------------------------------------------------------------- quote validation
_SUBS = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", " ": " ",
         "•": " ", "·": " "}


def norm(text: str) -> str:
    """Whitespace-normalized, case-folded text with typographic quotes and dashes made plain. Used only to locate a
    quote; the stored quote is the model's text."""
    t = text or ""
    for a, b in _SUBS.items():
        t = t.replace(a, b)
    return re.sub(r"\s+", " ", t).strip().casefold()


def quote_found(quote: str, posting_norm: str) -> bool:
    q = norm(quote).strip(" .;,:-")
    return len(q) >= MIN_QUOTE_CHARS and q in posting_norm


def clean_item(raw: dict) -> dict | None:
    if not isinstance(raw, dict) or not isinstance(raw.get("quote"), str):
        return None
    tag = raw.get("tag") if isinstance(raw.get("tag"), str) else None
    if tag and (tag not in TAGS or not is_requirement_tag(tag)):
        tag = None
    label = str(raw.get("label") or "").strip()[:80] or (TAGS[tag].label if tag else "")
    cat = str(raw.get("category") or "").strip().lower()
    if cat not in CATEGORIES:
        cat = GROUP_CATEGORY.get(TAGS[tag].group, "other") if tag else "other"
    years = raw.get("years")
    years = years if isinstance(years, int) and 0 < years <= 45 else None
    level = raw.get("level") if isinstance(raw.get("level"), str) and raw.get("level") else None
    kind = "preferred" if str(raw.get("kind", "")).lower().startswith("pref") else "required"
    return {"quote": " ".join(raw["quote"].split())[:400], "kind": kind, "tag": tag, "label": label or raw["quote"][:40],
            "category": cat, "years": years, "level": level}


def validate_read(result: dict | None, title: str, description: str) -> dict:
    """Keep requirements whose quote is in the posting text; count the rest. Never raises."""
    pn = norm(f"{title}\n{description}")
    raw = (result or {}).get("requirements")
    raw = raw if isinstance(raw, list) else []
    kept, dropped, seen = [], 0, set()
    for r in raw:
        item = clean_item(r)
        if item is None or not quote_found(item["quote"], pn):
            dropped += 1
            continue
        key = norm(item["quote"])
        if key in seen:
            continue  # the same quote twice is one requirement
        seen.add(key)
        kept.append(item)
    auth = [a for a in ((result or {}).get("authorization") or []) if isinstance(a, str) and quote_found(a, pn)]
    region = (result or {}).get("region_quote") or ""
    return {"items": kept, "returned": len(raw), "dropped": dropped, "authorization": auth,
            "region_quote": region if isinstance(region, str) and quote_found(region, pn) else ""}


def drop_reason(result: dict | None, title: str, description: str) -> str | None:
    """Validation rule for escalation: a reason when the read fails, None when it passes."""
    if not result or not isinstance(result.get("requirements"), list):
        return "no requirement list returned"
    v = validate_read(result, title, description)
    if v["returned"] == 0:
        return "no requirements returned" if len(description.strip()) > 400 else None
    if v["dropped"] / v["returned"] > MAX_DROP_SHARE:
        return f"quote not found for {v['dropped']} of {v['returned']} requirements"
    return None


# --------------------------------------------------------------------------------------------- offline reader
_PREF_HEAD = re.compile(r"\b(preferred|nice to have|nice-to-have|bonus|plus|desired|ideally)\b", re.I)
_REQ_HEAD = re.compile(r"\b(requirements?|qualifications?|what you('ll)? (bring|need|have)|about you|you have|must have|"
                       r"who you are|you are|skills)\b", re.I)
_PREF_LINE = re.compile(r"\b(preferred|nice to have|is a plus|a plus|bonus|ideally|desired)\b", re.I)
_YEARS = re.compile(r"(\d{1,2})\+?\s*(?:or more\s+)?years", re.I)
_AUTH = re.compile(r"sponsor|work authori[sz]ation|authorized to work|citizenship|right to work", re.I)


def _lines(description: str) -> list[tuple[str, bool]]:
    """(line, is_bullet). Paragraphs are split into sentences."""
    out = []
    for raw in re.split(r"[\n\r]+", description or ""):
        bullet = bool(re.match(r"\s*[•\-*·–]\s*", raw))
        for part in re.split(r"(?<=[.;])\s+(?=[A-Z])", raw):
            s = part.strip(" \t•-*·–")
            if s:
                out.append((s, bullet))
    return out


def _heading(ln: str, bullet: bool) -> bool:
    """A section heading: not a bullet, and ends with a colon or is a short line (5 words or fewer) without a full stop."""
    return not bullet and (ln.endswith(":") and len(ln.split()) <= 8 or (len(ln.split()) <= 5 and not ln.endswith(".")))


def offline_read(title: str, description: str) -> dict:
    """Keyword reader: lines under requirement headings become requirements; preferred by heading or wording."""
    items, section = [], ""
    for ln, bullet in _lines(description):
        if _heading(ln, bullet) and not _YEARS.search(ln):
            section = ("preferred" if _PREF_HEAD.search(ln) else "required" if _REQ_HEAD.search(ln) else "")
            continue
        if _AUTH.search(ln):
            continue  # authorization is a screen, read separately below
        y = _YEARS.search(ln)
        if not section and not y:
            continue  # outside a requirement section, only stated experience counts
        tags = keyword_tags(ln)
        req_tags = [t for t in tags if is_requirement_tag(t) and TAGS[t].group not in ("geography", "segment")]
        tag = req_tags[0] if req_tags else None
        kind = "preferred" if section == "preferred" or _PREF_LINE.search(ln) else "required"
        items.append({"quote": ln[:300], "kind": kind, "tag": tag,
                      "label": TAGS[tag].label if tag else " ".join(ln.split()[:6]),
                      "category": GROUP_CATEGORY.get(TAGS[tag].group, "other") if tag else ("experience" if y else "other"),
                      "years": int(y.group(1)) if y and 0 < int(y.group(1)) <= 45 else None, "level": None})
    low = description.lower()
    yrs = [i["years"] for i in items if i["years"]]
    auth = [ln for ln, _ in _lines(description) if _AUTH.search(ln)]
    return {"requirements": items, "min_level": infer_level(title), "role_cluster": _guess_cluster(title),
            "scope": "global" if "global" in low else "", "years_required": max(yrs) if yrs else None,
            "no_sponsorship": bool(re.search(r"(not|unable to) (be able to )?(offer |provide )?(visa )?sponsor", low)),
            "authorization": auth[:3], "region_quote": ""}


def _guess_cluster(title: str) -> str:
    from ..extract import _guess_cluster as g

    return g(title)


# --------------------------------------------------------------------------------------------- one read
def read_posting(title: str, description: str, examples: str = "", *, run_id: int | None = None) -> dict:
    """One read (plus one escalation read only when validation fails). Returns the record stored on the posting."""
    from ..llm import complete_json_checked

    text = (description or "")[:30000]
    mode, escalated = "keyword", ""
    result = None
    if llm_available():
        ref = (f"Reference examples (similar postings with confirmed tags; calibrate only, do not copy):\n{examples}\n\n"
               if examples else "")
        result, escalated = complete_json_checked(
            READER_SYSTEM, f"{ref}Title: {title}\n\nPosting:\n{text}",
            lambda r: drop_reason(r, title, text), max_tokens=4000, agent="reader", run_id=run_id)
        mode = "llm" if result and isinstance(result.get("requirements"), list) else "keyword"
    if mode == "keyword":
        result = offline_read(title, text)
    return build_record(result, title, text, mode=mode, escalated=escalated)


def build_record(result: dict, title: str, description: str, *, mode: str, escalated: str = "") -> dict:
    v = validate_read(result, title, description)
    lvl = result.get("min_level") if result.get("min_level") in LEVELS else ""
    scope = result.get("scope") if result.get("scope") in SCOPES else ""
    yr = result.get("years_required")
    return {"version": READER_VERSION, "mode": mode, "items": v["items"], "returned": v["returned"],
            "dropped": v["dropped"], "escalated": escalated[:200],
            "min_level": lvl or infer_level(title),
            "role_cluster": result.get("role_cluster") if result.get("role_cluster") in CLUSTERS else "Other",
            "scope": "" if scope == "unknown" else scope,
            "years_required": yr if isinstance(yr, int) and 0 < yr <= 45 else None,
            "no_sponsorship": bool(result.get("no_sponsorship")), "authorization": v["authorization"],
            "region_quote": v["region_quote"]}


def usable_read(p) -> list[dict] | None:
    """The posting's requirement list when it was read by the current reader from the current text; else None (the
    posting keeps working from its old tags)."""
    r = getattr(p, "requirements", None) or {}
    if r.get("version") != READER_VERSION or r.get("hash") != (p.content_hash or "") or r.get("note"):
        return None
    return list(r.get("items") or [])


def fit_tags(p) -> list[str]:
    """Tags the fit uses. Under fit v1 (the default until the before / after is run) a posting read by reader v2 keeps
    scoring from the tags it had before that read, so deploying the reader does not move v1 fit; fit v2 and postings
    first seen after reader v2 use the reader v2 tags."""
    from ..scoring import fit_version

    prior = (getattr(p, "requirements", None) or {}).get("prior_tags")
    return list(prior) if fit_version() == "v1" and prior is not None else list(p.tags or [])


def read_meta(p) -> dict:
    r = getattr(p, "requirements", None) or {}
    return {"returned": r.get("returned", 0), "dropped": r.get("dropped", 0), "mode": r.get("mode", "")}


# --------------------------------------------------------------------------------------------- labels (tags)
def is_test(p: Posting) -> bool:
    """Every fifth labeled posting is held out: never shown as an example, used only to measure the reader."""
    return p.id % 5 == 0


def labeled(db: Session) -> list[Posting]:
    return [p for p in db.scalars(select(Posting)) if (p.read_check or {}).get("labels")]


def examples_for(db: Session, p: Posting, pool: list[Posting]) -> str:
    """The most similar labeled postings (training split only), found through the search index."""
    train = {str(x.id): x for x in pool if not is_test(x) and x.id != p.id}
    if not train:
        return ""
    from ..models import Chunk
    from ..rag.embeddings import embed

    try:
        qv = embed([f"{p.title}\n{(p.description or '')[:2000]}"], "query", quick=True)[0]
    except Exception:  # noqa: BLE001 — examples are optional
        return ""
    dist = Chunk.embedding.cosine_distance(qv)
    refs, out = [], []
    for c in db.scalars(select(Chunk).where(Chunk.owner_id.is_(None), Chunk.source_type == "posting",
                                            Chunk.source_ref.in_(list(train))).order_by(dist).limit(12)):
        if c.source_ref not in refs:
            refs.append(c.source_ref)
        if len(refs) >= EXAMPLES:
            break
    for ref in refs:
        x = train[ref]
        lab = x.read_check["labels"]
        out.append(f"- {x.company} — {x.title}: tags {sorted(t for t, v in lab.items() if v)}; "
                   f"not required: {sorted(t for t, v in lab.items() if not v)}")
    return "\n".join(out)


def apply_labels(p: Posting) -> None:
    """Your settled tags override the reader's for that posting."""
    lab = (p.read_check or {}).get("labels") or {}
    tags = set(p.tags or [])
    tags |= {t for t, v in lab.items() if v}
    tags -= {t for t, v in lab.items() if not v}
    p.tags = sorted(tags)


def majority(results: list[dict]) -> dict:
    """Majority vote over several reads (reader v1, kept for comparison runs)."""
    n = len(results)
    need = n // 2 + 1
    counts = Counter(t for r in results for t in set(r["tags"]))
    agreed = sorted(t for t, c in counts.items() if c >= need)
    disputed = sorted(t for t, c in counts.items() if c < need)
    mode = lambda k: Counter(r.get(k) for r in results if r.get(k)).most_common(1)[0][0] if any(r.get(k) for r in results) else ""  # noqa: E731
    yrs = sorted(r["years_required"] for r in results if isinstance(r.get("years_required"), int))
    return {"tags": agreed, "disputed": disputed, "level_band": mode("level_band"), "role_cluster": mode("role_cluster"),
            "scope": mode("scope"), "years_required": yrs[len(yrs) // 2] if yrs else None,
            "no_sponsorship": sum(bool(r.get("no_sponsorship")) for r in results) >= need,
            "unanimous": not disputed and len({r.get("level_band") for r in results}) == 1}


# --------------------------------------------------------------------------------------------- run
def pending(db: Session, limit: int) -> list[Posting]:
    rows = db.scalars(select(Posting).where(Posting.status.in_(("open", "unverified"))).order_by(Posting.id.desc()))
    def done(p: Posting) -> bool:
        r = p.requirements or {}
        return r.get("version") == READER_VERSION and r.get("hash") == (p.content_hash or "")

    return [p for p in rows if not done(p)][:limit]


def apply_record(p: Posting, rec: dict) -> None:
    """Store the read and derive the posting fields the rest of the app uses (tags, level, scope, years, sponsorship)."""
    prior = (p.requirements or {}).get("prior_tags")  # tags before the first v2 read, kept for the before / after
    p.requirements = {**rec, "hash": p.content_hash or "", "read_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                      "prior_tags": prior if prior is not None else (list(p.tags) if p.tags else None)}
    tags = sorted({i["tag"] for i in rec["items"] if i.get("tag")})
    from ..scoring import fit_version

    before = p.read_check or {}
    # A posting already read by the earlier reader, with unchanged text, keeps its level, cluster, scope, years and
    # sponsorship while fit v1 is in force: the v2 values are stored in p.requirements only, so deploying the new
    # reader moves no screen and no fit number until FIT_VERSION=v2 is chosen after the before / after.
    keep_v1 = fit_version() == "v1" and bool(p.role_cluster) and before.get("hash") == (p.content_hash or "")
    p.tags = tags
    if not keep_v1:
        p.level_band = rec["min_level"] or p.level_band
        p.role_cluster = check_cluster(rec["role_cluster"] or "Other", tags, p.title)
        p.scope = rec["scope"] or p.scope
        p.years_required = rec["years_required"]
        p.no_sponsorship = rec["no_sponsorship"] or p.no_sponsorship
        kept = before.get("level")  # the level agent's assessment outranks the reader's stated minimum
        if kept and kept.get("hash") == p.content_hash and kept.get("confidence") in ("high", "medium"):
            p.level_band = kept.get("band") or p.level_band
            if kept.get("scope") not in (None, "", "unknown"):
                p.scope = kept["scope"]
    if rec["authorization"] and not p.auth_text:
        p.auth_text = " | ".join(rec["authorization"])[:2000]
    old = p.read_check or {}
    lvl = old.get("level")  # the level assessment stays while the posting text is unchanged
    p.read_check = {"hash": p.content_hash, "runs": 1, "mode": rec["mode"], "disputed": [], "unanimous": True,
                    "model_tags": tags, "examples": False, "reader_version": READER_VERSION,
                    "dropped": rec["dropped"], "returned": rec["returned"],
                    **({"labels": old["labels"]} if old.get("labels") else {}),
                    **({"level": lvl} if lvl and lvl.get("hash") == p.content_hash else {})}
    apply_labels(p)


def _reader_cost_since(db: Session, start: datetime) -> float:
    from sqlalchemy import func

    from ..models import UsageLog

    return float(db.scalar(select(func.coalesce(func.sum(UsageLog.cost_usd), 0.0))
                           .where(UsageLog.agent == "reader", UsageLog.at >= start)) or 0.0)


def run(db: Session, run_id: int | None, limit: int = 150) -> dict:
    start = datetime.now(timezone.utc)
    todo = pending(db, limit)
    pool = labeled(db) if llm_available() else []
    done = dropped = escalated = title_only = 0
    stopped = ""
    for p in todo:
        if not (p.description or "").strip() and p.url and not (p.read_check or {}).get("fetch_tried"):
            from .sourcing import fetch_description, fingerprint

            text = fetch_description(p.url)
            p.read_check = {**(p.read_check or {}), "fetch_tried": True}
            if text:
                p.description = text[:30000]
                p.content_hash = fingerprint(p.title, p.description)
        if not (p.description or "").strip():
            p.read_check = {**(p.read_check or {}), "hash": p.content_hash, "runs": 0, "fetch_tried": True,
                            "note": "no description text; title only"}
            p.requirements = {"version": READER_VERSION, "hash": p.content_hash or "", "note": "no description text"}
            title_only += 1
            db.commit()
            continue
        try:
            ex = examples_for(db, p, pool) if pool and not is_test(p) else ""
            rec = read_posting(p.title, p.description, ex, run_id=run_id)
        except BudgetExceeded as err:
            stopped = str(err)
            break
        apply_record(p, rec)
        p.read_check["examples"] = bool(ex)
        done += 1
        dropped += rec["dropped"]
        escalated += bool(rec["escalated"])
        db.commit()
    db.commit()
    cost = _reader_cost_since(db, start) if done else 0.0
    return {"read": done, "quotes_dropped": dropped, "escalated": escalated, "title_only": title_only,
            "reads_each": 1, "reader_version": READER_VERSION, "cost_usd": round(cost, 4),
            "cost_per_posting_usd": round(cost / done, 5) if done else None,
            **({"stopped": stopped} if stopped else {})}


# --------------------------------------------------------------------------------------------- measuring the reader
def _tokens(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9+#]+", norm(s)))


def same_requirement(a: str, b: str) -> bool:
    """Two quotes name the same requirement when one contains the other or their words overlap by half or more."""
    na, nb = norm(a).strip(" .;,:"), norm(b).strip(" .;,:")
    if na and nb and (na in nb or nb in na):
        return True
    ta, tb = _tokens(a), _tokens(b)
    return bool(ta and tb) and len(ta & tb) / len(ta | tb) >= 0.5


def compare(pred: list[dict], expected: list[dict]) -> dict:
    """Greedy one-to-one matching of predicted and labeled requirements by quote. Kind and tag agreement are counted
    over matched pairs."""
    used: set[int] = set()
    tp = kind_ok = tag_ok = 0
    for p in pred:
        j = next((j for j, e in enumerate(expected) if j not in used and same_requirement(p["quote"], e["quote"])), None)
        if j is None:
            continue
        used.add(j)
        tp += 1
        e = expected[j]
        kind_ok += p.get("kind") == e.get("kind", "required")
        tag_ok += (p.get("tag") or None) == (e.get("tag") or None)
    return {"tp": tp, "fp": len(pred) - tp, "fn": len(expected) - tp, "kind_ok": kind_ok, "tag_ok": tag_ok}


def summarize(rows: list[dict]) -> dict:
    tp, fp, fn = (sum(r[k] for r in rows) for k in ("tp", "fp", "fn"))
    kind_ok, tag_ok = sum(r["kind_ok"] for r in rows), sum(r["tag_ok"] for r in rows)
    return {"postings": len(rows), "tp": tp, "fp": fp, "fn": fn,
            "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(tp / (tp + fn), 3) if tp + fn else None,
            "kind_agreement": round(kind_ok / tp, 3) if tp else None,
            "tag_agreement": round(tag_ok / tp, 3) if tp else None}


def evaluate_reader(db: Session) -> dict:
    """Held-out test: compare the reader's own tags with your settled labels (no model calls)."""
    tp = fp = fn = 0
    per: dict[str, list[int]] = {}
    n = 0
    for p in labeled(db):
        if not is_test(p) or "model_tags" not in (p.read_check or {}):
            continue
        n += 1
        got = set(p.read_check["model_tags"])
        for t, v in p.read_check["labels"].items():
            hit = t in got
            tp += hit and v
            fp += hit and not v
            fn += (not hit) and v
            per.setdefault(t, [0, 0])[0 if hit == v else 1] += 1
    prec = tp / (tp + fp) if tp + fp else None
    rec = tp / (tp + fn) if tp + fn else None
    worst = sorted(((t, w) for t, (r, w) in per.items() if w), key=lambda x: -x[1])[:5]
    return {"test_postings": n, "precision": round(prec, 2) if prec is not None else None,
            "recall": round(rec, 2) if rec is not None else None, "most_missed_tags": worst,
            "labeled_postings": len(labeled(db))}
