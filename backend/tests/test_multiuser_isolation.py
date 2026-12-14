"""Multi-user hardening: two ordinary users and the administrator never see or spend each other's things.
Findings 1, 2, 3, 12, 13, 14, 15, 16 of the 2026-12-14 review."""

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest

CV = ("Experience\nDirector, Partnerships\nAcme · Full-time\nJan 2018 - Present · 8 yrs\nLed partnerships and revenue share deals.\n"
      "Education\nBS Engineering\n") * 3


def _new(client, tag):
    _admin(client)  # the first account is the administrator: make sure it exists before any ordinary user
    email = f"{tag}-{uuid.uuid4().hex[:8]}@example.com"
    r = client.post("/api/auth/signup", json={"email": email, "password": "password123", "name": tag})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["user"]


def _admin(client):
    r = client.post("/api/auth/login", json={"email": "admin@example.com", "password": "password123"})
    if r.status_code != 200:
        r = client.post("/api/auth/signup", json={"email": "admin@example.com", "password": "password123", "name": "A"})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["is_admin"]
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture()
def inbox(tmp_path, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "inbox_dir", str(tmp_path))
    return tmp_path


def _req(inbox):
    f = inbox / "requests.json"
    return json.loads(f.read_text())["pending"] if f.exists() else []


# ---- 2: default secret ----
def test_default_token_secret_is_refused():
    from app.config import Settings

    for bad in ("change-me-in-production", "change-me", "", "  "):
        with pytest.raises(ValueError, match="JWT_SECRET"):
            Settings(jwt_secret=bad, _env_file=None)
    assert Settings(jwt_secret="x" * 40, _env_file=None).jwt_secret == "x" * 40
    # with nothing set the shipped default applies and the app refuses to start
    import os
    old = os.environ.pop("JWT_SECRET", None)
    try:
        with pytest.raises(ValueError, match="JWT_SECRET"):
            Settings(_env_file=None)
    finally:
        if old is not None:
            os.environ["JWT_SECRET"] = old


# ---- 1: link import is administrator-only ----
def test_link_import_admin_only_and_not_written(client, inbox):
    from app.agents import inbox as ib
    from app.db import SessionLocal
    from app.models import Profile

    h, u = _new(client, "linkuser")
    r = client.post("/api/profile/linkedin", json={"url": "https://www.linkedin.com/in/someone-else/"}, headers=h)
    assert r.status_code == 403 and "PDF" in r.json()["detail"]
    assert client.get("/api/profile", headers=h).json()["linkedin_url"] == ""
    # even a request already sitting in the database is never written to the file the Mac task reads
    with SessionLocal() as db:
        p = db.query(Profile).filter(Profile.user_id == u["id"]).one()
        p.linkedin_url, p.linkedin_import = "https://www.linkedin.com/in/someone-else/", {"status": "requested"}
        db.commit()
        ib.write_profile_requests(db)
        assert json.loads((inbox / "profile_requests.json").read_text())["pending"] == []
        # and a result file for that user is rejected, not stored
        (inbox / "self_x.json").write_text(json.dumps({"kind": "self_profile", "user_id": u["id"],
                                                       "experience_text": CV}))
        out = ib.run(db, None)
        assert "administrator only" in out["results"][0]["rejected"]
        db.refresh(p)
        assert p.linkedin_import.get("status") == "requested"
    # the administrator's own link still works and is written
    ah = _admin(client)
    assert client.post("/api/profile/linkedin", json={"url": "https://www.linkedin.com/in/owner-name/"}, headers=ah).status_code == 200
    pend = json.loads((inbox / "profile_requests.json").read_text())["pending"]
    assert len(pend) == 1 and pend[0]["url"].endswith("/owner-name/")
    client.delete("/api/profile/linkedin/import", headers=ah)


# ---- 3: custom role visibility and approval ----
def test_custom_role_visible_to_creator_and_admin_only(client, inbox):
    ha, ua = _new(client, "roleA")
    hb, _ = _new(client, "roleB")
    ah = _admin(client)
    role = f"Head of Widget Ops {uuid.uuid4().hex[:6]}"
    r = client.post("/api/scorecard/families", json={"name": role}, headers=ha).json()
    assert r["approval"] == "pending"
    keys = lambda h: {f["key"] for f in client.get("/api/scorecard/families", headers=h).json()["families"]}  # noqa: E731
    assert role in keys(ha) and role in keys(ah) and role not in keys(hb)
    assert not any(p["family"] == role for p in _req(inbox))  # holder collection not queued
    # the other user cannot read its provisional page either (falls back to the default family)
    assert client.get("/api/scorecard/provisional", params={"family": role}, headers=hb).json()["family"] != role
    # the administrator sees one proposal; the creator sees it as waiting; the other user does not
    props = client.get("/api/agents/proposals", headers=ah).json()["proposals"]
    mine = [p for p in props if p["status"] == "pending" and role in p["title"]]
    assert len(mine) == 1
    assert client.get("/api/agents/proposals", headers=hb).status_code == 403
    assert client.post(f"/api/agents/proposals/{mine[0]['id']}", json={"decision": "approve"}, headers=ha).status_code == 403
    assert client.post(f"/api/agents/proposals/{mine[0]['id']}", json={"decision": "approve"}, headers=ah).status_code == 200
    assert any(p["family"] == role for p in _req(inbox))  # now queued
    assert role in keys(ha) and role not in keys(hb)  # approval does not make it public
    fams = {f["key"]: f for f in client.get("/api/scorecard/families", headers=ha).json()["families"]}
    assert fams[role]["role_approval"] == "approved"


def test_admin_roles_behave_as_before(client, inbox):
    ah = _admin(client)
    role = f"Head of Owner Role {uuid.uuid4().hex[:6]}"
    r = client.post("/api/scorecard/families", json={"name": role}, headers=ah).json()
    assert r["approval"] == "approved"
    assert any(p["family"] == role for p in _req(inbox))
    fams = {f["key"]: f for f in client.get("/api/scorecard/families", headers=ah).json()["families"]}
    assert fams[role]["state"] == "requested"


def test_same_role_typed_by_two_users_is_visible_to_both_only(client, inbox):
    ha, _ = _new(client, "sameA")
    hb, _ = _new(client, "sameB")
    hc, _ = _new(client, "sameC")
    role = f"Head of Shared Thing {uuid.uuid4().hex[:6]}"
    client.post("/api/scorecard/families", json={"name": role}, headers=ha)
    client.post("/api/scorecard/families", json={"name": role}, headers=hb)
    keys = lambda h: {f["key"] for f in client.get("/api/scorecard/families", headers=h).json()["families"]}  # noqa: E731
    assert role in keys(ha) and role in keys(hb) and role not in keys(hc)


# ---- 12: quotas ----
def test_search_quota_per_user_admin_exempt(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "quota_search_per_day", 2)
    ha, _ = _new(client, "qA")
    hb, _ = _new(client, "qB")
    ah = _admin(client)
    body = {"query": "partnerships director"}
    assert [client.post("/api/matches/search", json=body, headers=ha).status_code for _ in range(2)] == [200, 200]
    r = client.post("/api/matches/search", json=body, headers=ha)
    assert r.status_code == 429 and "Daily limit" in r.json()["detail"] and "web job searches" in r.json()["detail"]
    assert client.post("/api/matches/search", json=body, headers=hb).status_code == 200  # other user unaffected
    assert all(client.post("/api/matches/search", json=body, headers=ah).status_code == 200 for _ in range(4))


def test_ask_quota(client, monkeypatch):
    from app.config import get_settings
    from app.routers import ask as ask_router

    monkeypatch.setattr(get_settings(), "quota_ask_per_day", 1)
    monkeypatch.setattr(ask_router, "llm_available", lambda: True)
    monkeypatch.setattr(ask_router.ask_agent, "answer", lambda db, user, q: {"answer": "ok", "sources": [], "mode": "agent"})
    ha, _ = _new(client, "askA")
    hb, _ = _new(client, "askB")
    assert client.post("/api/ask", json={"question": "where do I stand?"}, headers=ha).status_code == 200
    r = client.post("/api/ask", json={"question": "again?"}, headers=ha)
    assert r.status_code == 429 and "questions to the Ask agent" in r.json()["detail"]
    assert client.post("/api/ask", json={"question": "me too"}, headers=hb).status_code == 200


def test_location_and_role_quota_never_block_saving(client, inbox, monkeypatch):
    from app.config import get_settings
    from app.db import SessionLocal
    from app.models import AgentRun

    s = get_settings()
    monkeypatch.setattr(s, "quota_locations_per_day", 1)
    monkeypatch.setattr(s, "quota_role_added_per_day", 1)
    h, _ = _new(client, "locq")
    r1 = client.put("/api/profile", json={"locations": ["Austin"]}, headers=h).json()
    assert "search for postings" in r1["note"]
    r2 = client.put("/api/profile", json={"locations": ["Austin", "Denver"]}, headers=h).json()
    assert r2["profile"]["locations"] == ["Austin", "Denver"] and "Daily limit" in r2["note"]
    with SessionLocal() as db:
        n = db.query(AgentRun).filter(AgentRun.kind == "locations").count()
    client.put("/api/profile", json={"locations": ["Austin", "Denver", "Miami"]}, headers=h)
    with SessionLocal() as db:
        assert db.query(AgentRun).filter(AgentRun.kind == "locations").count() == n  # no extra paid run
    assert client.post("/api/scorecard/families", json={"name": f"Head of One {uuid.uuid4().hex[:5]}"}, headers=h).status_code == 200
    r = client.post("/api/scorecard/families", json={"name": f"Head of Two {uuid.uuid4().hex[:5]}"}, headers=h)
    assert r.status_code == 429 and "added roles" in r.json()["detail"]


def test_quota_window_is_rolling(client, monkeypatch):
    from app import quota
    from app.config import get_settings
    from app.db import SessionLocal
    from app.models import User, UserAction

    monkeypatch.setattr(get_settings(), "quota_search_per_day", 1)
    _, u = _new(client, "roll")
    with SessionLocal() as db:
        user = db.get(User, u["id"])
        db.add(UserAction(user_id=u["id"], action="search", at=datetime.now(timezone.utc) - timedelta(hours=25)))
        db.commit()
        assert quota.available(db, user, "search")
        quota.charge(db, user, "search")
        assert not quota.available(db, user, "search")


# ---- 13: Ask proposes, the user confirms ----
def test_ask_find_new_postings_only_proposes(client):
    from app.agents import ask_agent
    from app.db import SessionLocal
    from app.models import AgentRun, Profile, User

    h, u = _new(client, "proposer")
    with SessionLocal() as db:
        user = db.get(User, u["id"])
        before = db.query(AgentRun).count()
        ctx = ask_agent.Ctx(db, user)
        out = ask_agent.run_tool(ctx, "find_new_postings", {"add_locations": ["Paris", "Oslo", 7]})
        assert out["search_started"] is False and out["profile_changed"] is False
        assert out["proposed_action"]["needs_confirmation"] and out["proposed_action"]["add_locations"] == ["Paris", "Oslo"]
        assert ctx.proposed == [out["proposed_action"]]
        assert db.query(AgentRun).count() == before
        assert db.query(Profile).filter(Profile.user_id == u["id"]).one().locations in (None, [])
    # the user's own confirmation does it, and counts against the quota
    r = client.post("/api/profile/locations/confirm", json={"add_locations": ["Paris", "Oslo"]}, headers=h).json()
    assert r["search_started"] and r["added_to_profile"] == ["Paris", "Oslo"]
    assert client.get("/api/profile", headers=h).json()["locations"] == ["Paris", "Oslo"]


def test_ask_answer_carries_proposed_actions(client, monkeypatch):
    from types import SimpleNamespace as NS

    from app.agents import ask_agent
    from app.db import SessionLocal
    from app.models import User

    _, u = _new(client, "propose2")
    block = lambda **k: NS(model_dump=lambda exclude_none=True: k, **k)  # noqa: E731
    seq = iter([[block(type="tool_use", id="t1", name="find_new_postings", input={"add_locations": ["Lisbon"]})],
                [block(type="text", text="- Proposed a search in Lisbon; confirm it in the app.")]])
    monkeypatch.setattr(ask_agent, "create", lambda **k: (NS(content=next(seq)), "m"))
    with SessionLocal() as db:
        out = ask_agent.answer(db, db.get(User, u["id"]), "search Lisbon please")
    assert out["proposed_actions"][0]["add_locations"] == ["Lisbon"]
    assert "search_started" not in json.dumps(out["proposed_actions"])


# ---- 14: runs, proposals and spend are per user ----
def test_status_and_brief_show_only_own_runs_proposals_spend(client, inbox):
    from app.agents import analyst, ask_agent
    from app.db import SessionLocal
    from app.models import AgentRun, Proposal, UsageLog, User

    ha, ua = _new(client, "stA")
    hb, ub = _new(client, "stB")
    ah = _admin(client)
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        ra = AgentRun(kind="role_added", status="done", requested_by=ua["id"], created_at=now)
        rb = AgentRun(kind="locations", status="done", requested_by=ub["id"], created_at=now)
        db.add_all([ra, rb])
        db.flush()
        db.add_all([UsageLog(agent="ask", run_id=ra.id, model="m", cost_usd=1.25, at=now),
                    UsageLog(agent="ask", run_id=rb.id, model="m", cost_usd=7.0, at=now)])
        db.add(Proposal(kind="holders", title="GLOBAL holders batch", payload={"cluster": "Partnerships", "rows": []}))
        db.add(Proposal(kind="role_family", title="Role of A", payload={"family": "Role of A", "user_id": ua["id"]}))
        db.commit()
        ids = (ra.id, rb.id)
    sa = client.get("/api/agents/status", headers=ha).json()
    sb = client.get("/api/agents/status", headers=hb).json()
    sx = client.get("/api/agents/status", headers=ah).json()
    assert {r["id"] for r in sa["runs"]} == {ids[0]} and {r["id"] for r in sb["runs"]} == {ids[1]}
    assert sa["budget"]["spent_usd"] == 1.25 and sb["budget"]["spent_usd"] == 7.0
    assert sa["pending"] == 1 and sb["pending"] == 0
    assert ids[0] in {r["id"] for r in sx["runs"]} and ids[1] in {r["id"] for r in sx["runs"]}
    assert sx["budget"]["spent_usd"] >= 8.25 and sx["pending"] >= 2  # the owner sees everything
    with SessionLocal() as db:
        ca = ask_agent.run_tool(ask_agent.Ctx(db, db.get(User, ua["id"])), "get_agent_status", {})
        cb = ask_agent.run_tool(ask_agent.Ctx(db, db.get(User, ub["id"])), "get_agent_status", {})
        cx = ask_agent.run_tool(ask_agent.Ctx(db, db.query(User).filter(User.is_admin.is_(True)).first()), "get_agent_status", {})
        assert ca["waiting_for_approval"] == ["Role of A"] and cb["waiting_for_approval"] == []
        assert "GLOBAL holders batch" in cx["waiting_for_approval"]
        assert [r["kind"] for r in ca["recent_runs"]] == ["role_added"] and [r["kind"] for r in cb["recent_runs"]] == ["locations"]
        assert ca["api_spend_month_usd"] == 1.25 and cb["api_spend_month_usd"] == 7.0
        ev = {"passing": [], "base": None}
        fa = analyst.facts(db, db.get(User, ua["id"]), ev, None, {})
        fb = analyst.facts(db, db.get(User, ub["id"]), ev, None, {})
        fx = analyst.facts(db, db.query(User).filter(User.is_admin.is_(True)).first(), ev, None, {})
        assert fa["pending_decisions"] == ["Role of A"] and fb["pending_decisions"] == []
        assert "GLOBAL holders batch" in fx["pending_decisions"]
        assert fa["api_spend_month_usd"] == 1.25 and fb["api_spend_month_usd"] == 7.0
        db.query(Proposal).filter(Proposal.title.in_(["GLOBAL holders batch", "Role of A"])).delete(synchronize_session=False)
        db.commit()


# ---- 15: lockout is per email and per address, never global ----
def test_login_lock_is_never_global(client, monkeypatch):
    from app.config import get_settings
    from app.routers import auth

    monkeypatch.setattr(get_settings(), "login_max_failures", 2)
    auth._fails.clear()
    _, u = _new(client, "lockee")
    ip = lambda a: {"X-Forwarded-For": a}  # noqa: E731
    # one address guessing many accounts hits its own limit (2 x 10), nobody else's
    for i in range(20):
        assert client.post("/api/auth/login", json={"email": f"nobody{i}@example.com", "password": "x"},
                           headers=ip("203.0.113.9")).status_code == 401
    assert client.post("/api/auth/login", json={"email": u["email"], "password": "password123"},
                       headers=ip("203.0.113.9")).status_code == 429
    assert client.post("/api/auth/login", json={"email": u["email"], "password": "password123"},
                       headers=ip("198.51.100.4")).status_code == 200
    # failures on one email lock that email only
    auth._fails.clear()
    for _ in range(2):
        client.post("/api/auth/login", json={"email": u["email"], "password": "bad"}, headers=ip("198.51.100.5"))
    assert client.post("/api/auth/login", json={"email": u["email"], "password": "password123"},
                       headers=ip("198.51.100.6")).status_code == 429
    _, other = _new(client, "bystander")
    assert client.post("/api/auth/login", json={"email": other["email"], "password": "password123"},
                       headers=ip("198.51.100.6")).status_code == 200
    assert "*" not in auth._fails
    auth._fails.clear()


# ---- 16: deletion, consent, no peer data from uploads ----
def test_account_deletion_removes_link_request_and_roles(client, inbox):
    from app.agents import inbox as ib
    from app.db import SessionLocal
    from app.models import PoolRequest, Profile, Proposal, User

    ha, ua = _new(client, "delA")
    hb, ub = _new(client, "delB")
    role_only = f"Head of Only A {uuid.uuid4().hex[:6]}"
    role_both = f"Head of Both {uuid.uuid4().hex[:6]}"
    client.post("/api/scorecard/families", json={"name": role_only}, headers=ha)
    client.post("/api/scorecard/families", json={"name": role_both}, headers=ha)
    client.post("/api/scorecard/families", json={"name": role_both}, headers=hb)
    with SessionLocal() as db:  # A is an administrator here, so a link request of theirs is written
        a = db.get(User, ua["id"])
        a.is_admin = True
        p = db.query(Profile).filter(Profile.user_id == ua["id"]).one()
        p.linkedin_url, p.linkedin_import = "https://www.linkedin.com/in/del-a/", {"status": "requested"}
        db.commit()
        ib.write_profile_requests(db)
        assert "del-a" in (inbox / "profile_requests.json").read_text()
    assert client.delete("/api/auth/me", headers=ha).json() == {"deleted": True}
    assert "del-a" not in (inbox / "profile_requests.json").read_text()
    with SessionLocal() as db:
        names = {r.family: r for r in db.query(PoolRequest)}
        assert role_only not in names  # only they created it
        assert names[role_both].user_id == ub["id"] and not names[role_both].shared_with
        assert not [x for x in db.query(Proposal).filter(Proposal.kind == "role_family", Proposal.status == "pending")
                    if x.payload.get("family") == role_only]
        assert [x for x in db.query(Proposal).filter(Proposal.kind == "role_family", Proposal.status == "pending")
                if x.payload.get("family") == role_both][0].payload["user_id"] == ub["id"]
    assert role_both in {f["key"] for f in client.get("/api/scorecard/families", headers=hb).json()["families"]}
    assert role_only not in {f["key"] for f in client.get("/api/scorecard/families", headers=_admin(client)).json()["families"]}
    assert not any(p["family"] in (role_only,) for p in _req(inbox))


def test_peer_use_consent_default_and_no_holders_from_uploads(client):
    from app.db import SessionLocal
    from app.models import ReferenceProfile

    h, _ = _new(client, "consent")
    assert client.get("/api/profile", headers=h).json()["peer_use_consent"] is False
    with SessionLocal() as db:
        before = db.query(ReferenceProfile).count()
    out = client.put("/api/profile", json={"peer_use_consent": True, "cv_text": CV, "experience_text": CV}, headers=h).json()
    assert out["profile"]["peer_use_consent"] is True
    assert client.get("/api/profile", headers=h).json()["peer_use_consent"] is True
    client.post("/api/profile/refresh", headers=h)
    client.post("/api/profile/cv", files={"file": ("cv.txt", CV.encode() * 2, "text/plain")}, headers=h)
    client.put("/api/profile", json={"peer_use_consent": False}, headers=h)
    assert client.get("/api/profile", headers=h).json()["peer_use_consent"] is False
    with SessionLocal() as db:  # nothing a user uploads or consents to ever becomes a role holder
        assert db.query(ReferenceProfile).count() == before


def test_deletion_clears_quota_rows(client):
    from app.db import SessionLocal
    from app.models import UserAction

    h, u = _new(client, "delq")
    client.post("/api/scorecard/families", json={"name": f"Head of Q {uuid.uuid4().hex[:5]}"}, headers=h)
    with SessionLocal() as db:
        assert db.query(UserAction).filter(UserAction.user_id == u["id"]).count() == 1
    client.delete("/api/auth/me", headers=h)
    with SessionLocal() as db:
        assert db.query(UserAction).filter(UserAction.user_id == u["id"]).count() == 0
