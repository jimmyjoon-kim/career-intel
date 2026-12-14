"""Reader v2 (B01 / B11): one read per posting, exact quotes checked in code, required / preferred, any function.
Offline: a fake model stands in for the API; precision / recall are measured on the labeled synthetic fixture."""

import json
from pathlib import Path

import pytest

from app.agents import requirements as rq
from app.taxonomy import TAGS

FIX = json.loads((Path(__file__).resolve().parents[1] / "seed" / "fit_labeled_postings.json").read_text())["postings"]


def test_fixture_is_valid():
    assert len(FIX) >= 12
    assert len({p["function"] for p in FIX}) >= 6  # commercial and non-commercial functions
    for p in FIX:
        for e in p["expected"]:
            assert e["quote"] in p["description"]
            assert e["kind"] in ("required", "preferred")
            assert e["tag"] is None or e["tag"] in TAGS


def test_quote_validation_drops_invented_quotes_and_counts_them():
    desc = "We need: \n- 10+ years   of experience in partnerships\n- Fluency in “Japanese”"
    res = {"requirements": [
        {"quote": "10+ years of experience in partnerships", "kind": "required", "tag": "func_partnerships"},
        {"quote": 'fluency in "Japanese"', "kind": "required", "tag": None, "label": "Japanese", "category": "language"},
        {"quote": "MBA from a top school", "kind": "required"},  # not in the posting
        {"quote": "of exp", "kind": "required"},  # too short to locate a requirement
        {"quote": "10+ years of experience in partnerships", "kind": "required"},  # duplicate
        "not a dict"]}
    v = rq.validate_read(res, "Director", desc)
    assert [i["quote"] for i in v["items"]] == ["10+ years of experience in partnerships", 'fluency in "Japanese"']
    assert v["returned"] == 6 and v["dropped"] == 3
    assert v["items"][1]["category"] == "language" and v["items"][1]["tag"] is None
    # an unknown or attribute tag is not kept as a tag
    v2 = rq.validate_read({"requirements": [{"quote": "Fluency in", "tag": "scope_global"},
                                            {"quote": "years   of experience in partnerships", "tag": "nope"}]}, "", desc)
    assert [i["tag"] for i in v2["items"]] == [None, None] and v2["dropped"] == 0


def test_drop_reason_rule():
    desc = "Requirements: experience in partnerships; experience in ad tech; a bachelor's degree; fluency in English."
    good = {"requirements": [{"quote": "experience in partnerships"}, {"quote": "experience in ad tech"},
                             {"quote": "a bachelor's degree"}, {"quote": "fluency in English"}]}
    assert rq.drop_reason(good, "", desc) is None
    one_bad = {"requirements": good["requirements"][:3] + [{"quote": "invented requirement text"}]}
    assert rq.drop_reason(one_bad, "", desc) is None  # 1 of 4 = 25%, at the limit
    two_bad = {"requirements": good["requirements"][:2] + [{"quote": "invented requirement one"},
                                                           {"quote": "invented requirement two"}]}
    assert "quote not found for 2 of 4" in rq.drop_reason(two_bad, "", desc)
    assert rq.drop_reason(None, "", desc) == "no requirement list returned"


def _fake_response(i: int, p: dict) -> dict:
    """A model answer with realistic faults: changed whitespace and quote marks, one invented requirement in every
    third posting, one kind flipped in every fourth, one requirement missed in every fifth."""
    items = []
    for j, e in enumerate(p["expected"]):
        if i % 5 == 0 and j == 0:
            continue
        kind = e["kind"]
        if i % 4 == 0 and j == 1:
            kind = "preferred" if kind == "required" else "required"
        items.append({"quote": "  " + e["quote"].replace(" ", "  ", 1).replace("'", "’") + " ", "kind": kind,
                      "tag": e["tag"], "label": e["quote"][:30], "category": "other", "years": None, "level": None})
    if i % 3 == 0:
        items.append({"quote": "Experience leading a global team of 500 engineers", "kind": "required", "tag": None,
                      "label": "invented", "category": "engineering"})
    return {"requirements": items, "min_level": "Director", "role_cluster": "Other", "scope": "global",
            "years_required": None, "no_sponsorship": False, "authorization": [], "region_quote": ""}


@pytest.fixture
def fake_model(monkeypatch):
    calls = []

    def install(responder):
        def fake_complete_json(system, user, max_tokens=3000, **kw):
            calls.append({"system": system, "user": user, **kw})
            return responder(user, kw)

        monkeypatch.setattr("app.llm.complete_json", fake_complete_json)
        monkeypatch.setattr(rq, "llm_available", lambda: True)
        return calls

    return install


def test_fake_model_precision_recall(fake_model):
    by_title = {p["title"]: (i, p) for i, p in enumerate(FIX)}

    def responder(user, kw):
        title = user.split("Title: ", 1)[1].split("\n", 1)[0]
        i, p = by_title[title]
        return _fake_response(i, p)

    calls = fake_model(responder)
    raw_rows, rows = [], []
    for i, p in enumerate(FIX):
        rec = rq.read_posting(p["title"], p["description"])
        assert rec["mode"] == "llm" and rec["version"] == rq.READER_VERSION
        raw = [rq.clean_item(x) for x in _fake_response(i, p)["requirements"]]
        raw_rows.append(rq.compare(raw, p["expected"]))
        rows.append(rq.compare(rec["items"], p["expected"]))
        assert rec["dropped"] == (1 if i % 3 == 0 else 0)
    before, after = rq.summarize(raw_rows), rq.summarize(rows)
    n_exp = sum(len(p["expected"]) for p in FIX)
    invented = sum(1 for i in range(len(FIX)) if i % 3 == 0)
    missed = sum(1 for i in range(len(FIX)) if i % 5 == 0)
    flipped = sum(1 for i in range(len(FIX)) if i % 4 == 0)
    # Validation removes every invented requirement and nothing real: precision 1.0, recall unchanged.
    assert after["fp"] == 0 and after["precision"] == 1.0
    assert before["fp"] == invented and before["precision"] < 1.0
    assert after["tp"] == n_exp - missed and after["recall"] == round((n_exp - missed) / n_exp, 3)
    assert after["kind_agreement"] == round((after["tp"] - flipped) / after["tp"], 3)
    assert after["tag_agreement"] == 1.0
    # One read per posting (no escalation needed: one invented quote in 4+ is within the limit) ...
    assert len(calls) == len(FIX) and all(c["agent"] == "reader" and not c.get("escalate") for c in calls)
    # ... with an identical instruction prefix, so the prompt cache applies; the posting text is only in the user turn.
    assert len({c["system"] for c in calls}) == 1
    assert all(p["description"].split("\n")[0] not in calls[0]["system"] for p in FIX)


def test_escalates_once_when_quotes_fail(fake_model):
    p = FIX[0]
    bad = {"requirements": [{"quote": f"invented requirement number {k}"} for k in range(4)]
           + [{"quote": p["expected"][0]["quote"]}]}
    good = _fake_response(1, p)
    calls = fake_model(lambda user, kw: good if kw.get("escalate") else bad)
    rec = rq.read_posting(p["title"], p["description"])
    assert len(calls) == 2 and "quote not found for 4 of 5" in calls[1]["escalate"]
    assert rec["escalated"].startswith("quote not found") and rec["dropped"] == 0
    assert len(rec["items"]) == len(good["requirements"])


def test_offline_reader_on_fixture():
    """Keyword reader (no API key): measured, not tuned. Requirement sections are read line by line."""
    rows = []
    for p in FIX:
        rec = rq.read_posting(p["title"], p["description"])
        assert rec["mode"] == "keyword"
        assert all(rq.quote_found(i["quote"], rq.norm(p["description"])) for i in rec["items"])
        assert not any("sponsor" in i["quote"] for i in rec["items"])  # authorization is a screen, not a requirement
        rows.append(rq.compare(rec["items"], p["expected"]))
    s = rq.summarize(rows)
    assert s["precision"] >= 0.9 and s["recall"] >= 0.9 and s["kind_agreement"] >= 0.9
    ps = rq.read_posting(FIX[0]["title"], FIX[0]["description"])
    assert ps["no_sponsorship"] and ps["authorization"]


def test_store_read_once_and_reread_on_change(client, monkeypatch):
    from app.db import SessionLocal
    from app.models import Posting

    p0 = FIX[6]
    with SessionLocal() as db:
        p = Posting(company="Synthetic Co", title=p0["title"], description=p0["description"], url="https://example.test/rq1",
                    status="open", content_hash="h1", tags=["func_bd"])
        db.add(p)
        db.commit()
        assert rq.usable_read(p) is None  # not yet re-read: keeps its old tags
        assert p in rq.pending(db, 10_000)
        rq.apply_record(p, rq.read_posting(p.title, p.description))
        db.commit()
        items = rq.usable_read(p)
        assert items and p.requirements["hash"] == "h1" and p.requirements["prior_tags"] == ["func_bd"]
        assert set(p.tags) == {i["tag"] for i in items if i["tag"]}
        monkeypatch.delenv("FIT_VERSION", raising=False)
        assert rq.fit_tags(p) == ["func_bd"]  # fit v1 (default) keeps scoring from the tags before the v2 read
        monkeypatch.setenv("FIT_VERSION", "v2")
        assert rq.fit_tags(p) == p.tags
        assert p not in rq.pending(db, 10_000)  # read once
        p.content_hash = "h2"  # text changed
        db.commit()
        assert rq.usable_read(p) is None and p in rq.pending(db, 10_000)
        p.content_hash = "h1"
        p.requirements = {**p.requirements, "version": rq.READER_VERSION - 1}  # reader changed
        db.commit()
        assert rq.usable_read(p) is None and p in rq.pending(db, 10_000)
        db.delete(p)
        db.commit()
