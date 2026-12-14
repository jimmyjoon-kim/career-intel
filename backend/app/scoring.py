"""Gate -> discrimination-weighted scoring.

1. Gate (pass/fail, never a number): level, excluded title terms, location/remote,
   work authorisation, posting status.
2. Market stats per role cluster: tag frequency -> COMMON MINIMUM (>=70%, weight 0 but a
   threshold), MID (30-70%, weight 1), DISCRIMINATOR (<30%, weight 3). Clusters with fewer
   than MIN_CLUSTER_N postings are merged into the nearest larger cluster by tag overlap.
3. Score = sum(weight * match) / sum(weight) over the posting's MID and DISCRIMINATOR tags.
   Hard gaps = COMMON MINIMUM tags the candidate scores below 1. Ranking: postings with a
   hard gap scored 0 rank below all others; each hard gap scored 0.5 subtracts 0.10.
No probabilities or hire likelihoods are produced anywhere.
"""

import os
import re
import math
from collections import Counter
from dataclasses import dataclass, field

from .taxonomy import LEVEL_RANK, TAGS

COMMON_MIN_PCT = 70
MID_PCT = 30
WEIGHTS = {"COMMON MINIMUM": 0, "MID": 1, "DISCRIMINATOR": 3}
MIN_CLUSTER_N = 8
HARD_GAP_PARTIAL_PENALTY = 0.10


@dataclass
class PostingView:
    id: int
    company: str
    title: str
    level_band: str
    role_cluster: str
    location: str
    remote_flag: str
    bay_area: bool
    no_sponsorship: bool
    status: str
    tags: list[str]
    years_required: int | None = None
    scope: str = ""
    # Reader v2 requirement list (None = not yet re-read: fit v1 from tags is used) and its read counts.
    requirements: list[dict] | None = None
    read_meta: dict = field(default_factory=dict)


@dataclass
class ProfileView:
    min_level: str = "Director"
    locations: list[str] = field(default_factory=list)
    remote_ok: bool = True
    needs_sponsorship: bool = False
    excluded_title_terms: list[str] = field(default_factory=list)
    work_auth: dict[str, str] = field(default_factory=dict)  # market -> "authorized" | "needs_sponsorship"
    exclude_country_scope: bool = False
    target_roles: list[str] = field(default_factory=list)
    years_experience: int | None = None
    matches: dict[str, float] = field(default_factory=dict)  # tag -> 0 | 0.5 | 1
    evidence: dict[str, str] = field(default_factory=dict)  # tag -> the profile line that evidences it


def classify(pct: float) -> str:
    if pct >= COMMON_MIN_PCT:
        return "COMMON MINIMUM"
    if pct >= MID_PCT:
        return "MID"
    return "DISCRIMINATOR"


def _tag_table(postings: list[PostingView]) -> dict:
    n = len(postings)
    counts = Counter(t for p in postings for t in set(p.tags))
    table = {}
    for tag, c in counts.items():
        pct = round(100 * c / n) if n else 0
        cls = classify(pct)
        table[tag] = {"count": c, "n": n, "pct": pct, "cls": cls, "weight": WEIGHTS[cls]}
    return table


def _cosine(a: Counter, b: Counter) -> float:
    dot = sum(a[k] * b.get(k, 0) for k in a)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def market_stats(postings: list[PostingView]) -> dict:
    """Per-cluster requirement statistics over open postings.

    Returns {"clusters": {name: {n, tags, merged_from}}, "assignment": {raw_cluster: effective},
    "all": {n, tags}}.
    """
    open_p = [p for p in postings if p.status == "open"]
    by_cluster: dict[str, list[PostingView]] = {}
    for p in open_p:
        by_cluster.setdefault(p.role_cluster or "Other", []).append(p)

    large = {c for c, ps in by_cluster.items() if len(ps) >= MIN_CLUSTER_N}
    profiles = {c: Counter(t for p in ps for t in p.tags) for c, ps in by_cluster.items()}
    assignment: dict[str, str] = {}
    for c in by_cluster:
        if c in large:
            assignment[c] = c
        elif large:
            assignment[c] = max(large, key=lambda L: _cosine(profiles[c], profiles[L]))
        else:
            assignment[c] = "ALL"

    merged: dict[str, list[PostingView]] = {}
    merged_from: dict[str, list[str]] = {}
    for c, ps in by_cluster.items():
        target = assignment[c]
        merged.setdefault(target, []).extend(ps)
        if target != c:
            merged_from.setdefault(target, []).append(c)

    clusters = {
        name: {"n": len(ps), "tags": _tag_table(ps), "merged_from": sorted(merged_from.get(name, []))}
        for name, ps in merged.items()
    }
    return {"clusters": clusters, "assignment": assignment, "all": {"n": len(open_p), "tags": _tag_table(open_p)}}


REGION_WORDS = {"us": "US", "usa": "US", "united states": "US", "north america": "US", "americas": "US",
                "apac": "APAC", "asia": "APAC", "asia pacific": "APAC", "asia-pacific": "APAC",
                "emea": "EMEA", "europe": "EMEA", "middle east": "EMEA", "latam": "LATAM", "latin america": "LATAM"}


def _location_ok(p: PostingView, prof: ProfileView) -> bool:
    if prof.remote_ok and p.remote_flag == "yes":
        return True
    if not [w for w in prof.locations if w.strip()]:
        return True  # no location preference: every location passes
    loc = p.location.lower()
    from .v2.market import regions

    for want in prof.locations:
        w = want.lower().strip()
        if not w:
            continue
        if w in REGION_WORDS and REGION_WORDS[w] in regions(p.location):  # a region you named ("APAC", "Europe")
            return True
        if w in ("sf bay area", "bay area") and p.bay_area:
            return True
        if w in loc:
            return True
        city = w.split(",")[0].strip()  # "Seoul, South Korea" matches a posting located in "Seoul"
        if len(city) >= 4 and city in loc:
            return True
        if w in ("remote", "remote us") and "remote" in loc and prof.remote_ok:
            return True
    return False


ROLE_STOP = {"head", "director", "senior", "vice", "president", "lead", "manager", "the", "and", "for"}


def gate_split(p: PostingView, prof: ProfileView) -> tuple[list[str], list[str]]:
    """(hard, soft). Hard rules end the match: closed posting, sponsorship you need but it rules out, words you excluded.
    Soft rules are your stated preferences: level, location, single-country scope, function, unconfirmed listing.
    Postings that miss only soft rules are still scored and shown as 'worth a look' with the reason."""
    from .agents.sourcing import EXCLUDE, NON_COMMERCIAL

    hard: list[str] = []
    soft: list[str] = []
    if p.status in ("closed", "stale"):
        hard.append(f"posting status: {p.status}")
    elif p.status != "open":
        soft.append("not yet confirmed on the employer's job board")
    needs = prof.needs_sponsorship
    if getattr(prof, "work_auth", None):  # authorization by market, when you gave it
        from .v2.market import posting_market

        mk = posting_market(p.title, p.location).get("market")
        if mk in prof.work_auth:
            needs = prof.work_auth[mk] == "needs_sponsorship"
    if needs and p.no_sponsorship:
        hard.append("no visa sponsorship and candidate needs sponsorship")
    title = p.title.lower()
    for term in prof.excluded_title_terms:
        if term.strip() and term.lower().strip() in title:
            hard.append(f"title contains excluded term '{term}'")
    words = [[w for w in re.findall(r"[a-z]{3,}", r.lower()) if w not in ROLE_STOP] for r in getattr(prof, "target_roles", [])]
    in_target = any(ws and all(w in title for w in ws) for ws in words)
    if NON_COMMERCIAL.search(p.title or "") and not in_target:
        soft.append("outside your target functions" if getattr(prof, "target_roles", None)
                    else "not a commercial role (finance, legal, engineering or similar)")
    # Your own stated limits are strict: a posting below your lowest accepted level, or single-country when you asked
    # to leave those out, is screened out (not shown under "worth a look"). An unread level stays a soft flag.
    if p.level_band and LEVEL_RANK.get(p.level_band, 0) < LEVEL_RANK.get(prof.min_level, LEVEL_RANK["Director"]):
        hard.append(f"level {p.level_band} below your minimum ({prof.min_level})")
    elif not p.level_band:
        soft.append("level not read")
    if getattr(prof, "exclude_country_scope", False) and ((p.scope or "").lower() == "country" or EXCLUDE.search(p.title or "")):
        hard.append("single-country scope or Country Manager title")
    if not _location_ok(p, prof):
        soft.append("location outside your locations and not remote")
    return hard, soft


def gate(p: PostingView, prof: ProfileView) -> tuple[bool, list[str]]:
    hard, soft = gate_split(p, prof)
    return (not (hard or soft), hard + soft)


def fit_version() -> str:
    """FIT_VERSION=v2 selects fit v2; default v1 until the before / after (scripts/fit_before_after.py) has been run."""
    return "v2" if os.environ.get("FIT_VERSION", "v1").strip().lower() == "v2" else "v1"


def score(p: PostingView, prof: ProfileView, stats: dict, version: str | None = None) -> dict:
    """Job fit for one posting. version overrides FIT_VERSION (the before / after script scores both)."""
    v = version or fit_version()
    if v == "v2" and p.requirements:
        return score_v2(p, prof, stats)
    out = score_v1(p, prof, stats)
    out["fit_version"] = "v1"
    if v == "v2":
        out["fit_note"] = "requirements not yet re-read by reader v2; fit v1 from tags"
    return out


def score_v1(p: PostingView, prof: ProfileView, stats: dict) -> dict:
    cluster = stats["assignment"].get(p.role_cluster or "Other", "ALL")
    table = stats["clusters"].get(cluster, stats["all"])["tags"] if cluster != "ALL" else stats["all"]["tags"]

    num = den = 0.0
    gaps, hard_gaps = [], []
    for tag in p.tags:
        info = table.get(tag) or {"cls": "DISCRIMINATOR", "weight": 3, "pct": 0}
        m = float(prof.matches.get(tag, 0.0))
        t = TAGS.get(tag)
        entry = {
            "tag": tag,
            "label": t.label if t else tag,
            "cls": info["cls"],
            "pct": info.get("pct", 0),
            "match": m,
            "closable": bool(t and t.closable),
            "close_hint": t.close_hint if t else "",
        }
        if info["cls"] == "COMMON MINIMUM":
            if m < 1:
                hard_gaps.append(entry)
        else:
            num += info["weight"] * m
            den += info["weight"]
            if m < 1:
                gaps.append(entry)

    if p.years_required and prof.years_experience is not None and prof.years_experience < p.years_required:
        hard_gaps.append({
            "tag": "years_required", "label": f"{p.years_required}+ years experience", "cls": "COMMON MINIMUM",
            "pct": 100, "match": 0.5, "closable": False, "close_hint": "",
        })

    # Few requirements read say little: the fit is pulled toward 50% by a prior worth one discriminator requirement.
    # A posting with nothing read gets no fit at all (shown as "requirements not read"), never 100%.
    if den:
        weighted = round((num + FIT_PRIOR_W * 0.5) / (den + FIT_PRIOR_W), 3)
    elif p.tags:  # only common minimums read: fit = minimums met, pulled toward 50% the same way
        cm = [float(prof.matches.get(t, 0.0)) for t in p.tags]
        weighted = round((sum(cm) + FIT_PRIOR_W * 0.5) / (len(cm) + FIT_PRIOR_W), 3)
    else:
        weighted = 0.0
    zero_hard = any(g["match"] == 0 for g in hard_gaps)
    # continuous: a minimum met at m (0 < m < 1) costs 2 x penalty x (1 - m), so 0.5 costs the full penalty as before
    partial_hard = sum(2 * (1 - g["match"]) for g in hard_gaps if 0 < g["match"] < 1)
    rank_score = round(max(0.0, weighted - HARD_GAP_PARTIAL_PENALTY * partial_hard), 3)
    gaps.sort(key=lambda g: (-WEIGHTS.get(g["cls"], 1), g["match"]))
    return {
        "cluster": cluster,
        "weighted_score": weighted,
        "rank_score": rank_score,
        "requirements_read": len(p.tags),
        "not_read": not p.tags,
        "has_zero_hard_gap": zero_hard,
        "hard_gaps": hard_gaps,
        "gaps": gaps,
        "tags": list(p.tags),
    }


FIT_PRIOR_W = 3.0


def rank_key(result: dict) -> tuple:
    """Postings without hard gaps first, then by match; ties go to the posting with more tagged requirements,
    since a full match on two requirements says less than a full match on ten."""
    return (bool(result.get("not_read")), result["has_zero_hard_gap"], -result["rank_score"], -len(result.get("tags") or []))


def gap_summary(results: list[dict], top_n: int = 10) -> list[dict]:
    """Aggregate gaps across gate-passing postings, weighted by how often and how heavily they count."""
    agg: dict[str, dict] = {}
    for r in results:
        for g in r["hard_gaps"]:
            a = agg.setdefault(g["tag"], {**g, "postings": 0, "impact": 0.0, "hard": True})
            a["postings"] += 1
            a["impact"] += 5 * (1 - g["match"])
        for g in r["gaps"]:
            a = agg.setdefault(g["tag"], {**g, "postings": 0, "impact": 0.0, "hard": False})
            a["postings"] += 1
            a["impact"] += WEIGHTS.get(g["cls"], 1) * (1 - g["match"])
    out = sorted(agg.values(), key=lambda a: -a["impact"])
    for a in out:
        a["impact"] = round(a["impact"], 1)
    return out[:top_n]


# ------------------------------------------------------------------------------------------------ fit v2 (2026-12-14)
# Fit v2 scores the posting's own requirement list (reader v2): each requirement with its quote, required or preferred.
#   R = (sum of matches on required + PRIOR_COUNT x NEUTRAL) / (number required + PRIOR_COUNT)
#   P = the same over preferred requirements
#   fit = REQUIRED_SHARE x R + (1 - REQUIRED_SHARE) x P; fit = R when the posting lists no preferred requirement.
# The PRIOR_COUNT pseudo-requirements at NEUTRAL pull a short list toward the middle, so two met requirements cannot
# score 100. Hard screens (authorization, stated minimum level, country scope, location) stay in gate_split, outside
# the number; market fit (v2/market.py) is applied afterwards by services.evaluate as for v1.
REQUIRED_SHARE = 0.75  # judgment (plan C3): preferred items count, but a quarter of the weight at most
PRIOR_COUNT = 2.0  # judgment (plan C3): two pseudo-requirements; to be re-estimated from recorded outcomes
NEUTRAL = 0.5  # judgment: the value a requirement with no information takes; not your own average (plan C3 option)
YEARS_SHORT_MATCH = 0.5  # judgment, same as fit v1: stated years not reached counts as partly met
# A required item in these taxonomy groups (or stated years) at zero is flagged and ranks the posting lower.
CORE_GROUPS = ("management", "education", "domain")  # judgment (plan C3 "a required core item at zero is a flag")
# When fewer than this share of the reader's requirements had a quote found in the posting, the read is "partly read"
# and no fit number is shown.
PARTLY_READ_SHARE = 0.5  # judgment (plan C3: "under half read")


def _status(m: float) -> str:
    return "met" if m >= 1 else "partly met" if m > 0 else "not met"


def score_v2(p: PostingView, prof: ProfileView, stats: dict) -> dict:
    cluster = stats["assignment"].get(p.role_cluster or "Other", "ALL")
    items = [dict(i) for i in (p.requirements or [])]
    have_tags = {i["tag"] for i in items if i.get("tag")}
    # Market and ad tech side tags are read from the posting text by v2/geo.py and v2/segment.py, not by the reader.
    for t in p.tags:
        if t.startswith(("geo_", "seg_")) and t not in have_tags and t in TAGS:
            items.append({"quote": "", "kind": "required", "tag": t, "label": TAGS[t].label, "category": "commercial",
                          "years": None, "level": None, "source": "market and side reader"})
    has_years_item = any(not i.get("tag") and i.get("years") and i.get("category") == "experience" for i in items)
    if p.years_required and not has_years_item:
        items.append({"quote": "", "kind": "required", "tag": None, "label": f"{p.years_required}+ years experience",
                      "category": "experience", "years": p.years_required, "level": None, "source": "posting years"})

    detail = []
    for i in items:
        tag = i.get("tag")
        if tag:
            m = float(prof.matches.get(tag, 0.0))
            ev = prof.evidence.get(tag, "") if m > 0 else ""
            ev = ev or ("no evidence on your profile" if m == 0 else "read from your experience text")
            assessed = True
        elif i.get("years") and i.get("category") == "experience":
            yrs = prof.years_experience
            assessed = yrs is not None
            m = (1.0 if yrs >= i["years"] else YEARS_SHORT_MATCH) if assessed else 0.0
            ev = f"{yrs} years of experience on your profile" if assessed else "years of experience not read"
        else:
            m, assessed = 0.0, False
            ev = "not assessed: no taxonomy item for this requirement yet"
        t = TAGS.get(tag) if tag else None
        detail.append({"quote": i.get("quote", ""), "kind": i.get("kind", "required"), "tag": tag,
                       "label": i.get("label") or (t.label if t else ""), "category": i.get("category", "other"),
                       "assessed": assessed, "match": round(m, 2) if assessed else None,
                       "status": _status(m) if assessed else "not assessed", "evidence": ev,
                       "closable": bool(t and t.closable), "close_hint": t.close_hint if t else "",
                       "core": bool(t and t.group in CORE_GROUPS) or (not tag and i.get("category") == "experience"),
                       **({"source": i["source"]} if i.get("source") else {})})

    req = [d for d in detail if d["assessed"] and d["kind"] == "required"]
    pref = [d for d in detail if d["assessed"] and d["kind"] == "preferred"]
    R = (sum(d["match"] for d in req) + PRIOR_COUNT * NEUTRAL) / (len(req) + PRIOR_COUNT)
    P = (sum(d["match"] for d in pref) + PRIOR_COUNT * NEUTRAL) / (len(pref) + PRIOR_COUNT)
    fit = REQUIRED_SHARE * R + (1 - REQUIRED_SHARE) * P if pref else R
    meta = p.read_meta or {}
    returned, dropped = int(meta.get("returned") or 0), int(meta.get("dropped") or 0)
    partly = bool(returned) and (returned - dropped) < PARTLY_READ_SHARE * returned
    not_read = partly or not (req or pref)
    weighted = 0.0 if not_read else round(fit, 3)

    def entry(d: dict, cls: str) -> dict:
        return {"tag": d["tag"] or f"req:{d['label']}", "label": d["label"], "cls": cls, "pct": 0, "match": d["match"],
                "closable": d["closable"], "close_hint": d["close_hint"], "quote": d["quote"], "evidence": d["evidence"]}

    hard_gaps = [entry(d, "REQUIRED") for d in req if d["match"] < 1]
    gaps = [entry(d, "PREFERRED") for d in pref if d["match"] < 1]
    gaps.sort(key=lambda g: g["match"])
    zero_core = [d["label"] for d in req if d["match"] == 0 and d["core"]]
    n_un = sum(1 for d in detail if not d["assessed"])
    rm, pm = sum(d["match"] for d in req), sum(d["match"] for d in pref)
    summary = (f"meets {rm:g} of {len(req)} required; {pm:g} of {len(pref)} preferred"
               + (f"; {n_un} not assessed" if n_un else "")
               + ("; partly read (most quotes not found in the posting), no fit number" if partly else ""))
    return {
        "cluster": cluster,
        "weighted_score": weighted,
        "rank_score": weighted,
        "requirements_read": len(req) + len(pref),
        "not_read": not_read,
        "has_zero_hard_gap": bool(zero_core),
        "hard_gaps": hard_gaps,
        "gaps": gaps,
        "tags": list(p.tags),
        "fit_version": "v2",
        "fit_summary": summary,
        "required_met": round(rm, 2), "required_n": len(req),
        "preferred_met": round(pm, 2), "preferred_n": len(pref),
        "not_assessed_n": n_un, "partly_read": partly, "quotes_dropped": dropped,
        "required_zero_core": zero_core,
        "requirements_detail": detail,
        "fit_parts": {"required": round(R, 3), "preferred": round(P, 3) if pref else None,
                      "prior_count": PRIOR_COUNT, "neutral": NEUTRAL, "required_share": REQUIRED_SHARE if pref else 1.0},
    }
