"""Scorecard page (2026-12-14): top tier first, gap ledger, score labeled as resemblance, progress per family,
read-only GET. Synthetic data only."""
import json

from app.v2.model import Reference, base_scorecard

EXPERIENCE = """Experience
Head of Partnerships
Acme Cloud · Full-time
Jan 2021 - Present · 5 yrs 11 mos
- Led partnerships and business development with app publishers and advertisers.
- Grew partner revenue 40% across 25 partners.
Director, Business Development
Beta Apps · Full-time
Mar 2015 - Dec 2020 · 5 yrs 10 mos
- Built the channel partner program from zero; managed a team of 6.
"""


def _signup(client, email):
    r = client.post("/api/auth/signup", json={"email": email, "password": "password123", "name": "T"})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _texts(o) -> list[str]:
    if isinstance(o, str):
        return [o]
    if isinstance(o, dict):
        return [t for v in o.values() for t in _texts(v)]
    if isinstance(o, list):
        return [t for v in o for t in _texts(v)]
    return []


def _load_seed():
    from app.db import SessionLocal
    from app.v2.service import import_reference_seed

    with SessionLocal() as s:
        import_reference_seed(s)


def test_page_empty_state_then_top_tier_first(client):
    from sqlalchemy import func, select

    from app.db import SessionLocal
    from app.models import PoolRequest

    h = _signup(client, "page@example.com")
    _load_seed()
    empty = client.get("/api/scorecard/page", headers=h).json()
    assert empty["ready"] is False and "Profile" in empty["reason"] and empty["progress"]["families"] == []
    assert client.put("/api/profile", json={"experience_text": EXPERIENCE, "target_date": "2027-06"}, headers=h).status_code == 200
    # a GET must not write: no pool request is created or reopened by loading the page
    with SessionLocal() as s:
        s.query(PoolRequest).delete()
        s.commit()
    p = client.get("/api/scorecard/page", headers=h).json()
    with SessionLocal() as s:
        assert s.scalar(select(func.count(PoolRequest.id))) == 0
    assert p["ready"] and p["relocating"] is False
    tt = p["top_tier"]
    assert tt["n"] == p["card"]["top_tier"]["n"] and tt["consistent"]
    assert tt["n"] >= 5 and tt["employers"] >= 1 and tt["source"] and "Tier 1" in tt["basis"]
    assert {b["key"] for b in tt["before_hire"]} == {"tier", "LV"} and tt["numbers"][0]["n"] == tt["n"]
    assert p["score_label"].startswith("Resemblance to people who hold this role. Not validated")
    assert p["score_basis"]["n"] == p["card"]["n_reference"] and p["score_basis"]["model_version"]
    led = p["ledger"]
    assert led["months_left"] is not None and led["items"]
    for it in led["items"]:
        assert it["evidence"]["text"] and it["you"]["evidence"] and it["route"] in ("hire", "promotion", "time", "effort")
        assert it["months_basis"] in ("definition", "judgment")
    # no Python None leaks into any sentence, and no owner-specific wording
    for t in _texts({k: p[k] for k in ("top_tier", "ledger", "gap_plan", "focus", "notes")}):
        assert "None" not in t and "EMBA" not in t and "before your move" not in t, t
    assert "top quarter" not in json.dumps(p)


def test_progress_per_family_and_model_version(client):
    from app.db import SessionLocal
    from app.models import ScoreSnapshot, User

    h = _signup(client, "progress@example.com")
    _load_seed()
    client.put("/api/profile", json={"experience_text": EXPERIENCE}, headers=h)
    assert client.post("/api/profile/refresh", headers=h).json()["ok"]
    client.post("/api/profile/refresh", headers=h)
    pr = client.get("/api/scorecard/progress", headers=h).json()
    fam = next(f for f in pr["families"] if f["family"] == "Partnerships")
    assert len(fam["points"]) >= 2 and fam["change"] == 0 and fam["factors"]
    with SessionLocal() as s:
        uid = s.query(User).filter_by(email="progress@example.com").one().id
        s.add(ScoreSnapshot(user_id=uid, family="Partnerships", model_version="v9.9", score=10, position=5, factors=[]))
        s.commit()
    fam = next(f for f in client.get("/api/scorecard/progress", headers=h).json()["families"] if f["family"] == "Partnerships")
    assert fam["change"] is None and "not compared" in fam["note"]


def _ref(with_top=True):
    names = (["Google", "Meta", "Apple", "Amazon", "Microsoft"] if with_top else ["Acme"] * 5) + [f"C{i}" for i in range(20)]
    rows = []
    for i, n in enumerate(names):
        rows.append({"company": n, "title": "Head of Partnerships", "YOE": 10 + i % 8, "YOE_raw": 10 + i % 8, "CT": 1 + i % 3,
                     "tier": 1 + i % 3, "LV": i % 4, "LV_max": i % 4, "FN": (i % 4) / 3, "DM": (i % 5) / 4, "AC": i % 6,
                     "PD": i % 3, "rv": 2, "hired": f"2026-{1 + i % 9:02d}", "_as_of": "2026-11",
                     "roles_anon": [{"y0": 2010, "y1": 2016, "months": 72, "tier": 2, "lv": 0, "tags": ["func_bd"]},
                                    {"y0": 2016, "y1": 2025, "months": 108, "tier": 1 if i < 5 else 3, "lv": 1 + i % 2,
                                     "tags": ["func_partnerships"]}],
                     "tags": {"func_partnerships": 1.0, "func_bd": 1.0, "team_large": 1.0 if i < 5 else 0.0}})
    return Reference("Partnerships", rows)


def test_top_tier_profile_and_ledger_from_derived_values():
    from app.v2.gapplan import build_ledger
    from app.v2.service import top_tier_profile

    uf = {"YOE": 8, "YOE_raw": 8, "CT": 1, "tier": 3, "LV": 1, "LV_max": 1, "FN": 0.3, "DM": 0.2, "AC": 1,
          "tags": {"func_bd": 1.0}, "evidence": [], "roles": [], "degrees": [],
          "roles_anon": [{"y0": 2012, "y1": 2020, "months": 96, "tier": 3, "lv": 0, "tags": []}]}
    ref = _ref()
    card = base_scorecard(uf, ref, n_boot=10)
    tt = top_tier_profile(ref, card, uf, {"source": "test", "as_of": "2026-11"})
    assert tt["n"] == 5 and tt["consistent"] and tt["employers"] == 5 and tt["hired_range"] == ["2026-01", "2026-05"]
    assert tt["path"]["n"] == 5 and tt["path"]["sequences"][0]["steps"][0] == "Manager / IC"
    assert tt["path"]["years_at_major"]["median"] == 15.0 and tt["path"]["you"]["years_at_major"] == 0.0
    assert all("company" not in json.dumps(x) for x in tt["path"]["sequences"])  # no names, only bands
    led = build_ledger(card, uf, months_left=6, target_date="2027-06")
    assert led["reference"] == "top tier" and led["items"]
    sig = [i for i in led["items"] if i["kind"] == "signal"]
    assert any(i["tag"] == "team_large" and i["route"] == "effort" for i in sig)
    ct = [i for i in led["items"] if i["factor"] in ("CT", "PD", "FT")]
    assert all(i["route"] == "hire" and i["by_target_note"] for i in ct)
    # without a target date nothing is called closable or not
    assert all(i["by_target"] is None for i in build_ledger(card, uf, None)["items"])
    # no top tier: measured against the median holder, and the profile says why
    ref2 = _ref(with_top=False)
    card2 = base_scorecard(uf, ref2, n_boot=10)
    tt2 = top_tier_profile(ref2, card2, uf, {})
    assert tt2["n"] == 0 and "Fewer than 5" in tt2["empty_reason"]
    assert build_ledger(card2, uf, 6)["reference"] == "median holder"


def test_gap_plan_has_no_none_text():
    from app.v2.gapplan import build_gap_plan

    uf = {"YOE": 8, "YOE_raw": 8, "CT": 1, "LV": 1, "LV_max": 1, "FN": 0.3, "DM": 0.2, "AC": 1, "tags": {}}
    card = base_scorecard(uf, _ref(with_top=False), n_boot=10)
    for it in build_gap_plan(card, [], 6):
        assert "None" not in it["evidence"], it["evidence"]
