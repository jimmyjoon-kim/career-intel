"""Fit v2 (B02): required / preferred requirements with quotes, shrinkage toward neutral, screens outside the number,
v1 kept selectable."""

import pytest

from app import scoring
from app.scoring import (NEUTRAL, PRIOR_COUNT, REQUIRED_SHARE, PostingView, ProfileView, gate_split, market_stats,
                         rank_key, score)


def R(quote, kind="required", tag=None, **kw):
    return {"quote": quote, "kind": kind, "tag": tag, "label": kw.pop("label", quote[:20]),
            "category": kw.pop("category", "commercial"), "years": kw.pop("years", None), "level": None}


def P(i=1, reqs=None, tags=None, **kw):
    reqs = reqs or []
    base = dict(id=i, company=f"Co{i}", title="Director, Partnerships", level_band="Director", role_cluster="Partnerships",
                location="San Francisco, CA", remote_flag="hybrid", bay_area=True, no_sponsorship=False, status="open",
                tags=tags if tags is not None else sorted({r["tag"] for r in reqs if r["tag"]}), requirements=reqs)
    base.update(kw)
    return PostingView(**base)


STATS = market_stats([])
FULL = ProfileView(matches={"func_partnerships": 1.0, "func_bd": 1.0, "team_mgmt": 1.0, "domain_adtech": 1.0,
                            "domain_ai": 0.5, "edu_bachelors": 1.0},
                   evidence={"func_partnerships": 'Head of Partnerships: "owned 40 partner contracts"'})


def v2(p, prof=FULL):
    return score(p, prof, STATS, version="v2")


def test_default_is_v1_and_flag_selects_v2(monkeypatch):
    p = P(reqs=[R("partnerships experience", tag="func_partnerships")])
    monkeypatch.delenv("FIT_VERSION", raising=False)
    assert scoring.fit_version() == "v1" and score(p, FULL, STATS)["fit_version"] == "v1"
    monkeypatch.setenv("FIT_VERSION", "v2")
    assert score(p, FULL, STATS)["fit_version"] == "v2"


def test_not_yet_reread_postings_keep_v1_from_tags():
    old = P(reqs=None, tags=["func_partnerships", "domain_ai"], requirements=None)
    r = v2(old)
    assert r["fit_version"] == "v1" and "not yet re-read" in r["fit_note"]
    assert r["weighted_score"] == scoring.score_v1(old, FULL, STATS)["weighted_score"]


def test_short_list_cannot_score_100_and_shrinks_toward_neutral():
    one = v2(P(reqs=[R("partnerships experience", tag="func_partnerships")]))
    assert one["weighted_score"] == round((1 + PRIOR_COUNT * NEUTRAL) / (1 + PRIOR_COUNT), 3)  # 0.667
    many = v2(P(reqs=[R(f"req {k}", tag=t) for k, t in enumerate(["func_partnerships", "func_bd", "team_mgmt",
                                                                   "domain_adtech", "edu_bachelors"])]))
    assert one["weighted_score"] < many["weighted_score"] < 1.0
    assert "meets 1 of 1 required" in one["fit_summary"]


def test_required_weighs_more_than_preferred():
    base = [R("partnerships experience", tag="func_partnerships"), R("bd", tag="func_bd")]
    miss_pref = v2(P(reqs=base + [R("payments", "preferred", tag="skill_payments")]))
    miss_req = v2(P(reqs=base + [R("payments", "required", tag="skill_payments")]))
    assert miss_pref["weighted_score"] > miss_req["weighted_score"]
    Rv = (2 + PRIOR_COUNT * NEUTRAL) / (2 + PRIOR_COUNT)
    Pv = (0 + PRIOR_COUNT * NEUTRAL) / (1 + PRIOR_COUNT)
    assert miss_pref["weighted_score"] == round(REQUIRED_SHARE * Rv + (1 - REQUIRED_SHARE) * Pv, 3)
    assert [g["label"] for g in miss_pref["gaps"]] == ["payments"] and not miss_pref["hard_gaps"]
    assert [g["cls"] for g in miss_req["hard_gaps"]] == ["REQUIRED"]
    # no preferred list: fit is the required part alone (a posting is not marked down for listing no preferences)
    assert v2(P(reqs=base))["weighted_score"] == round(Rv, 3)


def test_monotone_in_evidence_and_list_length():
    reqs = [R("partnerships", tag="func_partnerships"), R("ai", tag="domain_ai"), R("pay", "preferred", tag="skill_payments")]
    lo = v2(P(reqs=reqs))["weighted_score"]
    better = ProfileView(matches={**FULL.matches, "domain_ai": 1.0, "skill_payments": 0.5})
    assert v2(P(reqs=reqs), better)["weighted_score"] > lo
    assert v2(P(reqs=reqs + [R("bd", tag="func_bd")]))["weighted_score"] > lo  # one more met requirement


def test_explanation_per_requirement():
    r = v2(P(reqs=[R("Partnerships leadership at scale", tag="func_partnerships"),
                   R("Experience in AI products", "preferred", tag="domain_ai"),
                   R("Fluency in Japanese", category="language")]))
    d = {x["label"][:10]: x for x in r["requirements_detail"]}
    part = d["Partnershi"]
    assert part["quote"] == "Partnerships leadership at scale" and part["kind"] == "required"
    assert part["status"] == "met" and "40 partner contracts" in part["evidence"]
    assert d["Experience"]["status"] == "partly met" and d["Experience"]["kind"] == "preferred"
    jp = d["Fluency in"]
    assert jp["status"] == "not assessed" and jp["match"] is None
    assert r["not_assessed_n"] == 1 and r["required_n"] == 1 and r["preferred_n"] == 1
    for k in ("weighted_score", "rank_score", "hard_gaps", "gaps", "has_zero_hard_gap", "not_read", "requirements_read",
              "cluster", "tags"):
        assert k in r  # existing fields kept for the current frontend


def test_years_and_core_zero_flag():
    prof = ProfileView(matches={"func_partnerships": 1.0}, years_experience=8)
    r = v2(P(reqs=[R("partnerships", tag="func_partnerships"), R("degree", tag="edu_bachelors")], years_required=10), prof)
    yrs = next(x for x in r["requirements_detail"] if x["category"] == "experience")
    assert yrs["match"] == scoring.YEARS_SHORT_MATCH and yrs["kind"] == "required"
    assert r["has_zero_hard_gap"] and r["required_zero_core"] == ["degree"]
    # a stated years requirement from the reader is not counted twice
    r2 = v2(P(reqs=[R("10+ years of experience", years=10, category="experience")], years_required=10), prof)
    assert sum(1 for x in r2["requirements_detail"] if x["category"] == "experience") == 1


def test_partly_read_and_unassessed_only_have_no_number():
    reqs = [R("partnerships", tag="func_partnerships")]
    pr = v2(P(reqs=reqs, read_meta={"returned": 5, "dropped": 4}))
    assert pr["not_read"] and pr["partly_read"] and pr["weighted_score"] == 0.0 and "partly read" in pr["fit_summary"]
    un = v2(P(reqs=[R("Fluency in Japanese", category="language")]))
    assert un["not_read"] and un["weighted_score"] == 0.0
    assert rank_key(un) > rank_key(v2(P(reqs=reqs)))  # no number ranks after any number


def test_market_tags_join_as_required_items():
    r = v2(P(reqs=[R("partnerships", tag="func_partnerships")], tags=["func_partnerships", "geo_us_market"]))
    geo = next(x for x in r["requirements_detail"] if x["tag"] == "geo_us_market")
    assert geo["kind"] == "required" and geo["status"] == "not met"


def test_screens_stay_outside_the_number():
    prof = ProfileView(min_level="VP", needs_sponsorship=True, matches=FULL.matches)
    p = P(reqs=[R("partnerships", tag="func_partnerships")], level_band="Director", no_sponsorship=True)
    hard, _ = gate_split(p, prof)
    assert any("below your minimum" in h for h in hard) and any("sponsorship" in h for h in hard)
    assert v2(p, prof)["weighted_score"] == v2(p, ProfileView(matches=FULL.matches))["weighted_score"]


@pytest.mark.parametrize("name", ["REQUIRED_SHARE", "PRIOR_COUNT", "NEUTRAL", "YEARS_SHORT_MATCH", "PARTLY_READ_SHARE"])
def test_parameters_are_labeled(name):
    import inspect

    src = inspect.getsource(scoring)
    line = next(ln for ln in src.splitlines() if ln.startswith(f"{name} ="))
    assert "judgment" in line or "measured" in line


def test_posting_detail_returns_v2_explanation(client, monkeypatch):
    from app.agents import requirements as rq
    from app.db import SessionLocal
    from app.models import Posting

    h = {"Authorization": "Bearer " + client.post("/api/auth/login", json={"email": "admin@example.com",
                                                                            "password": "password123"}).json()["token"]}
    with SessionLocal() as db:
        import json
        from pathlib import Path

        fx = json.loads((Path(__file__).resolve().parents[1] / "seed" / "fit_labeled_postings.json").read_text())["postings"][0]
        p = Posting(company="Synthetic Fit Co", title=fx["title"], description=fx["description"], status="open",
                    url="https://example.test/fit-v2", content_hash="fit-v2", location="San Francisco, CA")
        db.add(p)
        db.commit()
        rq.apply_record(p, rq.read_posting(p.title, p.description))
        db.commit()
        pid, n_items = p.id, len(p.requirements["items"])
    monkeypatch.setenv("FIT_VERSION", "v1")
    r1 = client.get(f"/api/postings/{pid}", headers=h).json()
    assert r1["fit_version"] == "v1" and "requirements_detail" not in r1
    monkeypatch.setenv("FIT_VERSION", "v2")
    r2 = client.get(f"/api/postings/{pid}", headers=h).json()
    assert n_items and r2["fit_version"] == "v2" and r2["requirements_detail"]
    assert {"quote", "kind", "status", "evidence"} <= set(r2["requirements_detail"][0])
    assert r2["fit_summary"].startswith("meets")
    for k in ("weighted_score", "rank_score", "hard_gaps", "gaps", "gate_pass", "posting"):
        assert k in r2
    with SessionLocal() as db:
        db.delete(db.get(Posting, pid))
        db.commit()
