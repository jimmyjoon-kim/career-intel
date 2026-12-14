"""Glue between the v2 model and the database."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import Profile, ReferenceProfile
from .model import Reference, base_scorecard
from .reader import CV_PREFIX, SOURCE_ORDER, education_by, extract_features, parse_education, parse_roles

SEED_DIR = Path(__file__).resolve().parents[2] / "seed"
DEFAULT_CLUSTER = "Partnerships"
# Reader tags that are also posting-requirement tags: experience evidence feeds posting matches.
SHARED_TAGS = ["func_partnerships", "func_bd", "func_channel", "domain_adtech", "domain_ai", "domain_saas", "domain_mobile",
               "skill_hyperscaler", "skill_govtech", "skill_consulting_firm_background", "skill_0to1_build",
               "team_mgmt", "team_large", "pnl_ownership", "func_sales_leadership"]


def merge_experience_tags(prof: Profile, feats: dict | None) -> None:
    """Store reader evidence as requirement matches (source 'experience'); never overrides your own settings."""
    current = dict(prof.tag_matches or {})
    for k in [k for k, v in current.items() if v.get("source") == "experience"]:
        current.pop(k)
    if feats:
        best: dict[str, dict] = {}
        for e in feats["evidence"]:
            key = (e["weight"], -SOURCE_ORDER.get(e["source"], 9))
            if e["tag"] in SHARED_TAGS and (e["tag"] not in best or key > best[e["tag"]][0]):
                best[e["tag"]] = (key, e)
        best = {t: v[1] for t, v in best.items()}
        for t, e in best.items():
            prev = current.get(t)
            if prev and (prev.get("source") == "user" or float(prev.get("match", 0)) >= e["weight"]):
                continue
            current[t] = {"match": e["weight"], "source": "experience",
                          "evidence": f'{e["role"]}: "{e["phrase"]}" ({e["source"]})'[:500]}
    # Wider requirement taxonomy (deal structuring, executive presence, etc.): keyword pass over the same text.
    text, _ = experience_source(prof)
    if text:
        from ..taxonomy import keyword_tags

        for t, snip in keyword_tags(text.replace(CV_PREFIX, "")).items():
            if t not in current or (current[t].get("source") == "keyword" and not t.startswith("edu_")):
                current[t] = {"match": 1.0, "source": "experience", "evidence": f'keyword in experience text: "{snip}"'[:500]}
    if feats and feats.get("degrees") is not None:  # education requirements from the parsed degrees, not keywords
        done = [d for d in feats["degrees"] if not d.get("in_progress")]
        for t, ok, what in (("edu_bachelors", any(d["level"] >= 1 for d in done), "completed bachelor's or higher"),
                            ("edu_technical", any(d.get("technical") for d in done), "completed technical degree")):
            prev = current.get(t)
            if ok and not (prev and prev.get("source") == "user"):
                d = next(d for d in done if (d["level"] >= 1 if t == "edu_bachelors" else d.get("technical")))
                current[t] = {"match": 1.0, "source": "education", "evidence": f'{what}: {d["text"][:200]}'}
    if feats and feats.get("roles"):
        import re as _re2

        from .reader import role_level
        from .segment import role_implied

        def _yr(v):
            m = _re2.search(r"(19|20)\d\d", str(v or ""))
            return int(m.group(0)) if m else _now_ym()[0]
        recent = [r for r in feats["roles"] if _yr(r.get("end")) >= _now_ym()[0] - 10]
        for t, ev in role_implied(recent, lambda r: role_level(dict(r, desc=r.get("desc") or []))[0]).items():
            prev = current.get(t)
            if prev and (prev.get("source") == "user" or float(prev.get("match", 0)) >= ev["match"]):
                continue
            current[t] = ev
    if feats and feats.get("segment"):
        for side, t in (("demand", "seg_demand_side"), ("supply", "seg_supply_side")):
            prev = current.get(t)
            if feats["segment"][side] and not (prev and prev.get("source") == "user"):
                current[t] = {"match": 1.0, "source": "experience", "evidence": f"your roles show the {side} side "
                              f"({feats['segment']['label']})"}
    if feats and feats.get("geo"):
        for t, (m, ev) in feats["geo"]["matches"].items():
            prev = current.get(t)
            if prev and (prev.get("source") == "user" or float(prev.get("match", 0)) >= m):
                continue
            current[t] = {"match": m, "source": "experience", "evidence": ev[:500]}
    prof.tag_matches = current


def import_reference_file(db: Session, path: Path) -> int:
    data = json.loads(path.read_text(encoding="utf-8"))
    # A reference file replaces its own earlier rows, so a re-read never leaves the previous rows behind.
    # (Only earlier rows from the same file: holders collected and read at hire are never deleted by a reload.)
    db.execute(delete(ReferenceProfile).where(ReferenceProfile.cluster == data["cluster"],
                                              ReferenceProfile.source == data["source"]))
    for r in data["rows"]:
        feats = {k: r.get(k) for k in ("YOE", "YOE_raw", "CT", "tier", "LV", "LV_max", "FN", "DM", "AC", "ED", "mba", "technical", "AI", "TK", "CT_tier_only")}
        feats["tags"] = r["tags"]
        db.add(ReferenceProfile(cluster=data["cluster"], company=r["company"], title=r["title"], features=feats,
                                source=data["source"], as_of=data.get("as_of", "")))
    db.commit()
    return len(data["rows"])


def import_reference_seed(db: Session) -> dict[str, int]:
    return {f.name: import_reference_file(db, f) for f in sorted(SEED_DIR.glob("reference_*.json"))}


def load_reference(db: Session, cluster: str = DEFAULT_CLUSTER) -> Reference | None:
    rows = list(db.scalars(select(ReferenceProfile).where(ReferenceProfile.cluster == cluster)))
    v2 = [r for r in rows if (r.features or {}).get("rv") == 2]
    if len(v2) >= 10:  # records read as of the hire date replace the older reads once there are enough
        rows = v2
    from .reader import title_level

    # Leader seats only (Director band and up). A title with no level word ("Strategic Partnerships") stays in: it was
    # collected as a leader seat and dropping it would thin small groups; titles read as below Director are left out.
    leaders = [r for r in rows if (1 if title_level(r.title) is None else title_level(r.title)) >= 1]
    if len(leaders) >= 10:
        rows = leaders
    if not rows:
        return None
    # "_as_of" (the file's collection month) is read by the top-tier summary only; the score never reads it.
    return Reference(cluster, [{"company": r.company, "title": r.title, **r.features, "_as_of": r.as_of} for r in rows])


def reference_meta(db: Session, cluster: str = DEFAULT_CLUSTER) -> dict:
    r = db.scalars(select(ReferenceProfile).where(ReferenceProfile.cluster == cluster)).first()
    return {"source": r.source, "as_of": r.as_of} if r else {}


def experience_source(prof: Profile | None) -> tuple[str, str]:
    if prof is None:
        return "", "none"
    if (prof.experience_text or "").strip():
        return prof.experience_text, "experience"
    if (prof.cv_text or "").strip():
        return prof.cv_text, "cv"
    return "", "none"


def user_features(prof: Profile | None, db: Session | None = None) -> dict | None:
    """db: the request's session, reused for the company caches (no extra sessions are opened when it is given)."""
    from .reader import merge_education, merge_roles, parse_linkedin

    text, source = experience_source(prof)
    roles, fmt = parse_roles(text)
    li_text = (prof.linkedin_text or "") if prof else ""
    li_roles = parse_linkedin(li_text) if li_text.strip() else []
    merge = None
    if li_roles:
        roles, merge = merge_roles(roles, li_roles)  # CV stays the base; LinkedIn adds detail and missing roles
        source = f"{source}+linkedin" if source != "none" else "linkedin"
    if not roles:
        return None
    f = extract_features(roles, overrides=(prof.role_reviews or {}) if prof else None)
    f["source"], f["format"], f["merge"] = source, fmt, merge
    edu = parse_education(text)
    if edu["ED"] is None and prof and prof.cv_text and text is not prof.cv_text:
        edu = parse_education(prof.cv_text) if parse_education(prof.cv_text)["degrees"] else edu
    if prof and (prof.linkedin_education or "").strip():
        edu = merge_education(edu, parse_education("Education: " + prof.linkedin_education.replace("\n", "; ")))
    f["ED"], f["degrees"] = edu["ED"], edu["degrees"]
    from .geo import user_geo

    f["geo"] = user_geo(roles, edu["degrees"])
    from .market import multi_months, target_market

    f["_market_roles"] = [{"title": r["title"], "company": r["company"], "location": r.get("location") or "",
                           "months": int(r.get("months") or 0), "desc": list(r.get("desc") or [])} for r in roles]
    f["multi_months"] = multi_months(f["_market_roles"])
    f["target_market"] = target_market(list(prof.locations or [])) if prof else None
    f["geo_us_months"] = f["geo"]["us_role_months"]
    from .reader import TAGPAT, company_tier, role_level
    import re as _re

    from .reader import TAG_VERSION
    from .segment import runs_unified, sides_from_tags

    recent = [r for r in roles if r["end"][0] >= _now_ym()[0] - 10]
    _rt = [{t for t, pat in TAGPAT.items() if _re.search(pat, " ".join([r["title"]] + list(r.get("desc") or [])), _re.I)}
           for r in recent]
    f["segment"] = sides_from_tags(_rt, unified_gm=any(runs_unified(r["company"], role_level(r)[0], t, r["title"])
                                                        for r, t in zip(recent, _rt)))
    f["roles_anon"] = [{"y0": r["start"][0], "y1": r["end"][0], "tv": TAG_VERSION,
                        "months": int(r.get("months") or 0), "tier": company_tier(r["company"]), "lv": role_level(r)[0],
                        "tags": sorted(t for t, pat in TAGPAT.items()
                                       if _re.search(pat, " ".join([r["title"]] + list(r.get("desc") or [])), _re.I))}
                       for r in roles]
    from .segment import runs_unified

    for ra, r in zip(f["roles_anon"], roles):
        ra["ugm"] = runs_unified(r["company"], ra["lv"], ra["tags"], r["title"])
    from .industry import user_path

    from contextlib import nullcontext

    def _session():
        if db is not None:
            return nullcontext(db)
        from ..db import SessionLocal

        return SessionLocal()
    try:
        from .industry import load_cache

        with _session() as s:
            cache = load_cache(s)
    except Exception:  # noqa: BLE001  (no database: listed companies only)
        cache = {}
    f["industry"] = user_path(roles, cache)
    try:
        from .industry import company_size, load_sizes

        with _session() as s:
            sizes = load_sizes(s)
        rr = f.get("recent_role") or {}
        f["LV_size"] = company_size(rr.get("company", ""), sizes)
        f["sizes_by_role"] = {r["company"]: company_size(r["company"], sizes) for r in roles}
        for ra, r in zip(f["roles_anon"], roles):
            ra["size"] = company_size(r["company"], sizes)
    except Exception:  # noqa: BLE001
        f["LV_size"] = "unknown"
    from .pedigree import education_signals, employer_signal

    f.update(employer_signal(roles, now=_now_ym()))
    f.update(education_signals(edu["degrees"]))
    target = (prof.target_date if prof else "") or ""
    f["target_date"] = target
    f["ED_target"] = education_by(edu["degrees"], target) if target else None
    from .signals import AI_DEGREE, combine

    # same rule as for holders: a completed AI degree counts; one in progress does not (it shows under your target date)
    ai_deg = [d for d in edu["degrees"] if AI_DEGREE.search(d["text"])]
    ai_now = 1.0 if any(not d["in_progress"] for d in ai_deg) else 0.0
    tech_deg = any(d["technical"] and not d["in_progress"] for d in edu["degrees"])
    combine(f, tech_degree=tech_deg, ai_degree=ai_now, now=_now_ym())
    f["AI_degrees"] = [d["text"] for d in ai_deg]
    if ai_deg and target and all(d["end"] and d["end"] <= target for d in ai_deg):
        f["AI_target"] = round(min(1.0, 0.6 * f["AI_work"] + 0.4), 3)
    else:
        f["AI_target"] = None
    return f


def _now_ym() -> tuple[int, int]:
    t = date.today()
    return (t.year, t.month)


def months_left(target: str) -> int | None:
    try:
        y, m = (int(x) for x in target.split("-"))
    except (ValueError, AttributeError):
        return None
    t = date.today()
    return max(0, (y - t.year) * 12 + (m - t.month))


def scorecard(db: Session, prof: Profile | None, *, n_boot: int = 1000,
              cluster: str = DEFAULT_CLUSTER) -> tuple[dict | None, dict | None, str]:
    """(card, features, reason). card is None when there is no reference set or no readable experience."""
    ref = load_reference(db, cluster)
    if ref is None or len(ref.rows) < 10:
        return None, None, (f"No group of {cluster} role holders yet." if cluster != DEFAULT_CLUSTER
                            else "No reference holders loaded. Run the seed step.")
    feats = user_features(prof, db)
    if feats is None:
        return None, None, ("No roles could be read. Paste your LinkedIn Experience text, or a CV whose roles carry dates "
                            "(for example 'Jan 2016 - Mar 2023', '03/2016 - 05/2023' or '2016.03 - 2023.05'), on the Profile page.")
    card = base_scorecard(feats, ref, months_left=months_left(prof.target_date if prof else ""), n_boot=n_boot)
    return card, feats, ""


def ready_keys(db: Session) -> set[str]:
    """Role families with a peer group (the same rule as families.status 'ready'), read only: no request is created or
    reopened here, so a page load never writes. The scheduled scoring step keeps the requests current."""
    from . import families

    return {f["key"] for f in families.all_families(db) if families.holders(db, f["key"]) >= families.READY_AT}


# ------------------------------------------------------------------ top tier: who they are and what they had at hire
FUNC_LABELS = {"func_partnerships": "Partnerships / alliances", "func_bd": "Business development",
               "func_channel": "Channel / reseller", "func_ad_sales": "Ad sales", "func_enterprise_sales": "Enterprise sales",
               "func_growth": "Growth", "func_supply_side": "Supply side (publishers)", "func_demand_side": "Demand side (advertisers)"}


def _median(xs: list[float]) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    m = len(xs) // 2
    return round(xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2, 1)


def _q(xs: list[float], q: float) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    return round(xs[min(len(xs) - 1, max(0, int(round(q * (len(xs) - 1)))))], 1)


def top_tier_rows(ref: Reference) -> tuple[list[dict], str | None]:
    """The top tier exactly as the model defines it (model.base_scorecard, v3.8): holders whose seat is at a Tier 1
    employer; Tier 1 or 2 if fewer than 5; none if fewer than 5 or if it would be every holder."""
    from .model import TOP_MIN
    from .reader import company_tier

    seat = [company_tier(r.get("company") or "") for r in ref.rows]
    top, basis = [r for r, t in zip(ref.rows, seat) if t == 1], "holders hired into Tier 1 employers"
    if len(top) < TOP_MIN:
        top, basis = [r for r, t in zip(ref.rows, seat) if t in (1, 2)], "holders hired into Tier 1 or Tier 2 employers"
    if len(top) < TOP_MIN or len(top) == len(ref.rows):
        return [], None
    return top, basis


def _path_steps(ra: list[dict]) -> list[int]:
    """Title bands held 12+ months before the hire, oldest first, repeats merged."""
    seq: list[int] = []
    for r in sorted(ra, key=lambda r: (r.get("y0") or 0, r.get("y1") or 0)):
        if r.get("lv") is None or int(r.get("months") or 0) < 12:
            continue
        if not seq or seq[-1] != r["lv"]:
            seq.append(int(r["lv"]))
    return seq


def top_tier_profile(ref: Reference, card: dict, feats: dict | None, meta: dict | None = None) -> dict:
    """Who the top tier is and what they had when they were hired, from stored derived values only (no names, links or
    text): seat counts, hire months, employer tier and level at hire, years of experience, major-company employers,
    the sequence of title bands before the hire and the function of their last role before it."""
    from collections import Counter

    from .reader import LEVEL_NAMES

    top, basis = top_tier_rows(ref)
    tt = card.get("top_tier") or {}
    out: dict = {"n": len(top), "of": ref.n, "basis": basis, "definition": tt.get("definition"),
                 "provisional": ref.n < 20, "source": (meta or {}).get("source", ""), "as_of": (meta or {}).get("as_of", ""),
                 "consistent": len(top) == (tt.get("n") or 0)}
    if not top:
        out["empty_reason"] = ("Fewer than 5 of these holders were hired into Tier 1 or Tier 2 employers, so no top tier is "
                               "shown yet. Gaps are measured against the median holder until more holders are collected.")
        return out
    hired = sorted(r["hired"] for r in top if r.get("hired"))
    files = sorted({r.get("_as_of") for r in top if r.get("_as_of")})
    out.update({
        "employers": len({(r.get("company") or "").strip().lower() for r in top if r.get("company")}),
        "hired_range": [hired[0], hired[-1]] if hired else None, "hired_known": len(hired),
        "collected": [files[0], files[-1]] if files else None,
        "read_at_hire": sum(1 for r in top if r.get("rv") == 2),
    })
    k = len(top)

    def dist(key, names):
        vals = [r.get(key) for r in top if r.get(key) is not None]
        c = Counter(vals)
        return {"n": len(vals), "rows": [{"label": names(v), "count": c[v], "share": round(c[v] / len(vals), 2)}
                                         for v in sorted(c, reverse=True)]} if vals else {"n": 0, "rows": []}

    you = feats or {}
    before = [
        {"key": "tier", "label": "Employer tier of the last role held 12+ months before the hire",
         **dist("tier", lambda v: f"Tier {v}"),
         "you": f"Tier {you['tier']}" if you.get("tier") else None},
        {"key": "LV", "label": "Title band of the last role held 12+ months before the hire",
         **dist("LV", lambda v: LEVEL_NAMES.get(v, str(v))),
         "you": LEVEL_NAMES.get(you.get("LV")) if you.get("LV") is not None else None},
    ]
    yoe = [r.get("YOE") for r in top if r.get("YOE") is not None]
    pd = [r.get("PD") for r in top if r.get("PD") is not None]
    nums = [
        {"key": "YOE", "label": "Years of experience at hire", "n": len(yoe), "median": _median(yoe),
         "p25": _q(yoe, 0.25), "p75": _q(yoe, 0.75), "you": you.get("YOE_raw")},
        {"key": "PD", "label": "Distinct Tier 1 / 2 employers before the hire (12+ month roles)", "n": len(pd),
         "median": _median(pd), "share_any": round(sum(1 for v in pd if v > 0) / len(pd), 2) if pd else None,
         "you": you.get("PD")},
    ]
    # Path before the hire, from the anonymized role list (holders read at hire only).
    with_ra = [r for r in top if r.get("roles_anon")]
    seqs = Counter(tuple(_path_steps(r["roles_anon"])[-4:]) for r in with_ra)
    band_years: dict[int, list[float]] = {}
    major_years, last_fn = [], Counter()
    for r in with_ra:
        per: dict[int, int] = {}
        for x in r["roles_anon"]:
            if x.get("lv") is not None:
                per[int(x["lv"])] = per.get(int(x["lv"]), 0) + int(x.get("months") or 0)
        for b, m in per.items():
            band_years.setdefault(b, []).append(m / 12)
        major_years.append(sum(int(x.get("months") or 0) for x in r["roles_anon"] if x.get("tier") in (1, 2)) / 12)
        last = max(r["roles_anon"], key=lambda x: (x.get("y1") or 0, x.get("y0") or 0))
        for t in set(last.get("tags") or []) & set(FUNC_LABELS):
            last_fn[t] += 1
    n_ra = len(with_ra)
    you_seq = _path_steps(you.get("roles_anon") or [])
    out["path"] = {
        "n": n_ra,
        "sequences": [{"steps": [LEVEL_NAMES.get(b, str(b)) for b in sq], "count": c}
                      for sq, c in seqs.most_common(3) if sq],
        "years_at_band": [{"band": LEVEL_NAMES.get(b, str(b)), "held_by": len(v), "share": round(len(v) / n_ra, 2),
                           "median_years": _median(v)} for b, v in sorted(band_years.items())] if n_ra else [],
        "years_at_major": {"median": _median(major_years),
                           "share_any": round(sum(1 for v in major_years if v > 0) / n_ra, 2)} if n_ra else None,
        "last_role_function": [{"tag": t, "label": FUNC_LABELS[t], "count": c, "share": round(c / n_ra, 2)}
                               for t, c in last_fn.most_common()] if n_ra else [],
        "you": {"steps": [LEVEL_NAMES.get(b, str(b)) for b in you_seq[-4:]],
                "years_at_major": round(sum(int(x.get("months") or 0) for x in (you.get("roles_anon") or [])
                                            if x.get("tier") in (1, 2)) / 12, 1) if you.get("roles_anon") else None},
        "note": (None if n_ra == k else f"The path is read for {n_ra} of {k} top-tier holders; the others were collected "
                 "before role lists were kept (from 2026-11-02)."),
    }
    out["before_hire"] = before
    out["numbers"] = nums
    out["signals"] = tt.get("distinct_signals") or []
    out["basis_note"] = (f"{out['read_at_hire']} of {k} read as of their hire date; the rest include the seat they hold now."
                         if out["read_at_hire"] < k else f"All {k} read as of their hire date.")
    return out
