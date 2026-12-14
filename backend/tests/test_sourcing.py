"""Job data: new board readers (recorded-shape fixtures), seed loading, per-user discovery, duplicates. Offline."""

import json

import httpx
import pytest

from app.agents import sources_common as sc
from app.agents import sources_recruitee, sources_smartrecruiters, sources_workable, sources_workday, sourcing
from app.models import Profile


@pytest.fixture(autouse=True)
def no_spacing(monkeypatch):
    monkeypatch.setattr(sc, "SPACING", 0)


def router(handler):
    """httpx client whose transport records every request and answers through handler(request) -> payload."""
    calls = []

    def go(req: httpx.Request):
        calls.append(req)
        out = handler(req)
        return out if isinstance(out, httpx.Response) else httpx.Response(200, json=out)

    c = httpx.Client(transport=httpx.MockTransport(go))
    c.calls = calls
    return c


# ---- fixtures: public API shapes written by hand ----------------------------------------------------------------------

SR_LIST = {"offset": 0, "limit": 100, "totalFound": 2, "content": [
    {"id": "743999001234", "name": "Director, Partnerships", "uuid": "a1", "releasedDate": "2026-12-01T10:00:00.000Z",
     "location": {"city": "New York", "region": "NY", "country": "us", "remote": False, "fullLocation": "New York, NY, United States"},
     "function": {"id": "sales", "label": "Sales"}, "ref": "https://api.smartrecruiters.com/v1/companies/acme/postings/743999001234"},
    {"id": "743999005678", "name": "Staff Software Engineer", "uuid": "a2", "releasedDate": "2026-11-20T10:00:00.000Z",
     "location": {"city": "Austin", "region": "TX", "country": "us", "remote": True}, "ref": "x"}]}
SR_DETAIL = {"id": "743999001234", "name": "Director, Partnerships", "jobAd": {"sections": {
    "companyDescription": {"title": "Company", "text": "<p>About Acme.</p>"},
    "jobDescription": {"title": "Job", "text": "<p>Lead partnerships. Pay $210,000 - $260,000.</p>"},
    "qualifications": {"title": "Qualifications", "text": "<ul><li>10 years</li></ul>"}}}}

WK_LIST = {"results": [
    {"id": 1, "shortcode": "A1B2C3D4E5", "title": "VP, Revenue", "remote": True, "published": "2026-12-02T00:00:00.000Z",
     "location": {"country": "United States", "countryCode": "US", "city": "Denver", "region": "Colorado"}, "department": ["Sales"]}],
    "nextPage": "tok2"}
WK_LIST2 = {"results": [
    {"id": 2, "shortcode": "F6E5D4C3B2", "title": "Director, Business Development", "remote": False, "published": "2026-11-28T00:00:00.000Z",
     "location": {"country": "United States", "city": "Boston", "region": "Massachusetts"}}]}
WK_DETAIL = {"description": "<p>Own revenue.</p>", "requirements": "<p>12 years</p>", "benefits": "<p>Health</p>"}

RC = {"offers": [
    {"id": 11, "title": "Head of Growth", "slug": "head-of-growth", "careers_url": "https://acme.recruitee.com/o/head-of-growth",
     "location": "Berlin, Germany", "city": "Berlin", "country": "Germany", "remote": False, "status": "published",
     "description": "<p>Grow it. $180,000 - $200,000</p>", "requirements": "<p>8 years</p>", "published_at": "2026-12-03 09:00:00 UTC"},
    {"id": 12, "title": "Draft role", "slug": "draft", "careers_url": "https://acme.recruitee.com/o/draft", "status": "draft"}]}

WD_PAGE1 = {"total": 3, "jobPostings": [
    {"title": "Director, Strategic Partnerships", "externalPath": "/job/Santa-Clara-CA/Director-Strategic-Partnerships_JR1999001",
     "locationsText": "Santa Clara, CA", "postedOn": "Posted 3 Days Ago", "bulletFields": ["JR1999001"]},
    {"title": "Senior Manager, Sales Operations", "externalPath": "/job/Remote-US/Sr-Manager-Sales-Ops_JR1999002",
     "locationsText": "2 Locations", "postedOn": "Posted Today", "bulletFields": ["JR1999002"]}]}
WD_PAGE2 = {"total": 3, "jobPostings": [
    {"title": "VP, Enterprise Sales", "externalPath": "/job/Austin-TX/VP-Enterprise-Sales_JR1999003",
     "locationsText": "Austin, TX", "postedOn": "Posted 30+ Days Ago", "bulletFields": ["JR1999003"]}]}
WD_DETAIL = {"jobPostingInfo": {"title": "Director, Strategic Partnerships", "location": "Santa Clara, CA", "startDate": "2026-12-08",
                                "jobDescription": "<p>Build partnerships with ecosystem leaders. $250,000 - $320,000</p>", "country": {"descriptor": "United States of America"}}}


def isolate_boards(db, monkeypatch, tmp_path):
    """No seed file, and every board already in the table switched off, so a run reads only the boards a test adds."""
    from app.models import Board

    empty = tmp_path / "none.json"
    empty.write_text("[]")
    monkeypatch.setattr(sourcing, "SEED_BOARDS", empty)
    sourcing.seed_boards(db)
    db.query(Board).update({"active": False})
    db.commit()


# ---- readers ----------------------------------------------------------------------------------------------------------

def test_smartrecruiters_reader_and_screen():
    def h(req):
        if req.url.path.endswith("/postings"):
            return SR_LIST
        assert req.url.path.endswith("/postings/743999001234")  # the engineer's text is never requested
        return SR_DETAIL
    c = router(h)
    jobs = sourcing.fetch_board(c, "smartrecruiters", "acme", screen=lambda t, loc: "Engineer" not in t, terms=("director",))
    assert len(jobs) == 2 and len(c.calls) == 2  # one list call + one detail call
    j = jobs[0]
    assert j["url"] == "https://jobs.smartrecruiters.com/acme/743999001234" and j["location"] == "New York, NY, United States"
    assert "Lead partnerships" in j["description"] and "10 years" in j["description"] and j["pay"].startswith("$210,000")
    assert j["posted"] == "2026-12-01" and jobs[1]["remote"] == "yes" and jobs[1]["description"] == ""
    assert c.calls[0].url.params["q"] == "director"


def test_workable_reader_pages_with_token():
    seen_tokens = []

    def h(req):
        if req.method == "POST":
            body = json.loads(req.content)
            seen_tokens.append(body["token"])
            assert body["query"] == "director"
            return WK_LIST if not body["token"] else WK_LIST2
        assert "/v2/accounts/acme/jobs/" in req.url.path
        return WK_DETAIL
    jobs = sourcing.fetch_board(router(h), "workable", "acme", terms=("director",))
    assert seen_tokens == ["", "tok2"] and [j["title"] for j in jobs] == ["VP, Revenue", "Director, Business Development"]
    assert jobs[0]["url"] == "https://apply.workable.com/acme/j/A1B2C3D4E5/" and jobs[0]["remote"] == "yes"
    assert jobs[0]["location"] == "Denver, Colorado, United States" and "12 years" in jobs[0]["description"] and jobs[1]["posted"] == "2026-11-28"


def test_recruitee_reader_skips_drafts():
    jobs = sourcing.fetch_board(router(lambda r: RC), "recruitee", "acme")
    assert len(jobs) == 1 and jobs[0]["title"] == "Head of Growth" and jobs[0]["pay"].startswith("$180,000")
    assert jobs[0]["url"] == "https://acme.recruitee.com/o/head-of-growth" and jobs[0]["location"] == "Berlin, Germany"


def test_workday_reader_pages_and_detail(monkeypatch):
    monkeypatch.setattr(sources_workday, "LIMIT", 2)
    bodies = []

    def h(req):
        if req.method == "POST":
            body = json.loads(req.content)
            bodies.append(body)
            return WD_PAGE1 if body["offset"] == 0 else WD_PAGE2
        return WD_DETAIL
    c = router(h)
    jobs = sourcing.fetch_board(c, "workday", "acme|wd5|AcmeCareers", terms=("director",),
                                screen=lambda t, loc: "Sales Operations" not in t)
    assert [b["offset"] for b in bodies] == [0, 2] and all(b["searchText"] == "director" and b["limit"] == 2 for b in bodies)
    assert all("/wday/cxs/acme/AcmeCareers/jobs" in str(r.url) for r in c.calls if r.method == "POST")
    assert len(jobs) == 3 and not jobs.truncated
    first = jobs[0]
    assert first["url"] == "https://acme.wd5.myworkdayjobs.com/AcmeCareers/job/Santa-Clara-CA/Director-Strategic-Partnerships_JR1999001"
    assert first["posted"] == "2026-12-08" and first["pay"].startswith("$250,000") and "ecosystem" in first["description"]
    assert jobs[1]["description"] == "" and jobs[1]["posted"] == ""  # screened out: no detail call, relative date not stored
    assert sourcing.board_marker("workday", "acme|wd5|AcmeCareers") == "acme.wd5.myworkdayjobs.com"
    with pytest.raises(ValueError):
        sourcing.fetch_board(c, "workday", "badslug")


def test_page_cap_marks_truncated(monkeypatch):
    monkeypatch.setattr(sources_workday, "LIMIT", 2)
    monkeypatch.setattr(sc, "PAGE_CAP", 2)
    page = {"total": 1000, "jobPostings": [{"title": "Director A", "externalPath": "/job/x/A_JR100000", "locationsText": "Remote, US"},
                                           {"title": "Director B", "externalPath": "/job/x/B_JR100001", "locationsText": "Remote, US"}]}
    c = router(lambda r: page)
    jobs = sourcing.fetch_board(c, "workday", "acme|wd1|Site", terms=("director",), screen=lambda t, loc: False)
    assert jobs.truncated and len(c.calls) == 2


def test_failing_board_does_not_stop_run(client, monkeypatch, tmp_path):
    from app.db import SessionLocal
    from app.models import Board

    def h(req):
        if "broken" in req.url.host or "broken" in req.url.path:
            return httpx.Response(404, json={})
        return RC
    with SessionLocal() as db:
        isolate_boards(db, monkeypatch, tmp_path)
        db.add_all([Board(ats="smartrecruiters", slug="broken-co", company="BrokenCo"),
                    Board(ats="recruitee", slug="okco", company="OkCo")])
        db.commit()
        t = sourcing.run_boards(db, router(lambda r: h(r) if "broken" in str(r.url) else RC))
        assert "smartrecruiters/broken-co" in t["boards_failed"] and t["boards_ok"] == 1
        b = db.query(Board).filter(Board.slug == "broken-co").one()
        assert b.last_status.startswith("failed")
        db.query(Board).filter(Board.slug.in_(["broken-co", "okco"])).delete()
        db.query(Board).update({"active": True})
        from app.models import Posting
        db.query(Posting).filter(Posting.company == "OkCo").delete()
        db.commit()


def test_truncated_read_does_not_close_postings(client, monkeypatch, tmp_path):
    from app.db import SessionLocal
    from app.models import Board, Posting

    monkeypatch.setattr(sources_workday, "LIMIT", 2)
    monkeypatch.setattr(sc, "PAGE_CAP", 1)
    page = {"total": 500, "jobPostings": [{"title": "Director, Partnerships", "externalPath": "/job/US/Dir_JR200001", "locationsText": "Remote, US"},
                                          {"title": "Director, Ad Sales", "externalPath": "/job/US/Ads_JR200002", "locationsText": "Remote, US"}]}
    with SessionLocal() as db:
        isolate_boards(db, monkeypatch, tmp_path)
        db.add(Board(ats="workday", slug="capco|wd1|Jobs", company="CapCo"))
        old = Posting(company="CapCo", title="Director, Growth", url="https://capco.wd1.myworkdayjobs.com/Jobs/job/US/Old_JR200009",
                      source="workday", status="open", location="Remote, US", read_check={})
        db.add(old)
        db.commit()
        t = sourcing.run_boards(db, router(lambda r: page if r.method == "POST" else {"jobPostingInfo": {"jobDescription": "x"}}))
        db.refresh(old)
        assert old.status == "open" and "workday/capco|wd1|Jobs" in t["truncated"] and t["closed"] == 0
        db.query(Posting).filter(Posting.company == "CapCo").delete()
        db.query(Board).filter(Board.slug == "capco|wd1|Jobs").delete()
        db.query(Board).update({"active": True})
        db.commit()


# ---- seed loading -----------------------------------------------------------------------------------------------------

def test_seed_file_shape():
    rows = json.loads(sourcing.SEED_BOARDS.read_text())
    assert 150 <= len(rows) <= 260
    keys = [(r["ats"], r["slug"].lower()) for r in rows]
    assert len(keys) == len(set(keys))
    assert all(r["ats"] in sourcing.SUPPORTED_ATS and r["slug"] and r["company"] and r["verified"] is False for r in rows)
    assert all(r["slug"].count("|") == 2 for r in rows if r["ats"] == "workday")
    companies = [r["company"].lower() for r in rows]
    assert len(companies) == len(set(companies))  # one display name per employer: concentration counts it once


def test_seed_adds_missing_without_undoing_choices(client, tmp_path, monkeypatch):
    from app.db import SessionLocal
    from app.models import Board

    seed = tmp_path / "boards.json"
    seed.write_text(json.dumps([
        {"ats": "greenhouse", "slug": "seedco-a", "company": "SeedCo A", "verified": False},
        {"ats": "greenhouse", "slug": "seedco-b", "company": "SeedCo B", "verified": False},
        {"ats": "greenhouse", "slug": "SeedCo-C", "company": "SeedCo C", "verified": False},
        {"ats": "greenhouse", "slug": "seedco-c", "company": "SeedCo C again", "verified": False},
        {"ats": "workday", "slug": "seedco|wd5|Site", "company": "SeedCo D", "verified": False},
        {"ats": "taleo", "slug": "nope", "company": "Unsupported", "verified": False}]))
    monkeypatch.setattr(sourcing, "SEED_BOARDS", seed)
    with SessionLocal() as db:
        db.add_all([Board(ats="greenhouse", slug="SEEDCO-A", company="SeedCo A", active=False),  # switched off, other case
                    Board(ats="greenhouse", slug="seedco-b", company="SeedCo B", removed=True, active=False)])
        db.commit()
        assert db.query(Board).count() >= 2  # the table already has boards: seeding must still add the missing ones
        assert sourcing.seed_boards(db) >= 2
        rows = db.query(Board).filter(Board.slug.ilike("seedco%") | (Board.slug == "nope")).all()
        by = {(r.ats, r.slug.lower()): r for r in rows}
        assert len(rows) == 4  # a, b (not re-added), c once, workday once; unsupported type ignored
        assert by[("greenhouse", "seedco-a")].active is False and by[("greenhouse", "seedco-b")].removed is True
        assert ("greenhouse", "seedco-c") in by and ("workday", "seedco|wd5|site") in by
        again = db.query(Board).filter(Board.slug.ilike("seedco%")).count()
        sourcing.seed_boards(db)  # a second pass adds none of them again
        assert db.query(Board).filter(Board.slug.ilike("seedco%")).count() == again
        # removed and switched-off boards are not read
        db.query(Board).filter(~Board.slug.ilike("seedco%")).update({"active": False}, synchronize_session=False)
        db.query(Board).filter(Board.slug.in_(["seedco-c", "seedco|wd5|Site"])).update({"active": True}, synchronize_session=False)
        db.commit()
        t = sourcing.run_boards(db, router(lambda r: {"jobs": []}))
        assert t["boards_ok"] + len(t["boards_failed"]) == 2  # a is off and b removed: only c and the workday board are read
        assert not any("seedco-a" in f or "seedco-b" in f for f in t["boards_failed"])
        db.query(Board).update({"active": True})
        db.query(Board).filter(Board.slug.ilike("seedco%")).delete(synchronize_session=False)
        db.commit()


# ---- per-user discovery ------------------------------------------------------------------------------------------------

TODAY_KEPT = [  # (title, location) kept by the commercial Director+ screen before per-user discovery
    ("Director, Strategic Partnerships", "San Francisco, CA"), ("VP, Business Development", "Remote - US"),
    ("Head of Ad Sales", "New York, NY"), ("Director of Revenue, Mobile Apps", "United States"),
    ("General Manager, Gaming", "Seattle, WA"), ("Regional Director, Partnerships APAC", "Singapore"),
    ("Head of Growth Partnerships", ""), ("Vice President, Advertising Sales", "Austin, TX"),
    ("Director, Publisher Partnerships", "Remote"), ("Director, Alliances", "Boston, MA"),
    ("Managing Director, Sales", "Seoul, South Korea"), ("Senior Director, Go-to-Market Strategy", "Mountain View, CA"),
    ("VP Monetization", "Remote (US)"), ("Director, Ads Product Marketing Partnerships", "Los Angeles, CA"),
    ("Head of Developer Relations", "San Mateo, CA"), ("Chief Revenue Officer", "Chicago, IL"),
]
TODAY_DROPPED = [("Software Engineer", "Remote"), ("Director of Finance", "New York, NY"), ("Director, Partnerships", "London, UK"),
                 ("Senior Accountant, Revenue", "Austin, TX"), ("Recruiter", "Remote"), ("Manager, Partnerships", "New York, NY")]


def owner_profile(**kw):
    base = dict(user_id=1, target_roles=["Partnerships", "Ad Sales", "GM / Regional lead", "BD / Alliances", "Growth"],
                min_level="Director", locations=["Seoul, South Korea", "SF Bay Area"], relocating=True, remote_ok=True,
                work_auth={"US": "authorized"}, excluded_title_terms=[], exclude_country_scope=False)
    base.update(kw)
    return Profile(**base)


def test_owner_results_do_not_shrink():
    ext = sourcing._loc_pattern(["Seoul, South Korea", "Singapore"])
    t = sourcing.target_for(owner_profile(locations=["Seoul, South Korea", "Singapore", "SF Bay Area"]))
    for title, loc in TODAY_KEPT:
        assert sourcing.keep(title, loc, ext)[0], (title, loc)  # kept today
        assert t.accepts(title, loc)[0], (title, loc)  # and still kept
    for title, loc in TODAY_DROPPED:
        assert not sourcing.keep(title, loc, ext)[0] and not t.accepts(title, loc)[0], (title, loc)


def test_default_target_equals_old_screen():
    ext = sourcing._loc_pattern(["Tokyo, Japan"])
    d = sourcing.default_target(ext)
    for title, loc in TODAY_KEPT + TODAY_DROPPED + [("Country Manager, Japan", "Tokyo"), ("Head of Partnerships, EMEA", "London, UK"),
                                                    ("Engineering Director, Ads", "Remote"), ("Regional Manager, Ads Solutions (APAC)", "Singapore")]:
        assert d.accepts(title, loc)[0] == sourcing.keep(title, loc, ext)[0], (title, loc)


def test_country_scope_answer():
    strict = sourcing.target_for(owner_profile(exclude_country_scope=True, locations=["Tokyo, Japan", "SF Bay Area"]))
    loose = sourcing.target_for(owner_profile(exclude_country_scope=False, locations=["Tokyo, Japan", "SF Bay Area"]))
    assert not strict.accepts("Country Manager, Partnerships Japan", "Tokyo, Japan")[0]
    assert loose.accepts("Country Manager, Partnerships Japan", "Tokyo, Japan")[0]
    assert strict.accepts("Director, Partnerships", "San Francisco, CA")[0]
    # one user excluding country roles does not hide them from another user who wants them
    assert sourcing.keep_any("Country Manager, Partnerships Japan", "Tokyo, Japan", [strict, loose])[0]


def test_other_functions_and_levels():
    pm = sourcing.target_for(owner_profile(target_roles=["Product Management"], locations=["New York, NY"], relocating=False))
    assert pm.accepts("Director of Product Management", "New York, NY")[0] and pm.accepts("VP, Product", "Remote - US")[0]
    assert not pm.accepts("Director, Partnerships", "New York, NY")[0]  # not his role
    assert not pm.accepts("Senior Product Manager", "New York, NY")[0]  # below Director
    mgr = sourcing.target_for(owner_profile(target_roles=["Product Management"], min_level="Manager", locations=["New York, NY"]))
    assert mgr.accepts("Senior Product Manager", "New York, NY")[0]
    eng = sourcing.target_for(owner_profile(target_roles=["Engineering"], locations=["Remote"]))
    assert eng.accepts("Director of Engineering", "Remote - US")[0]  # engineering is his target, not excluded
    fin = sourcing.target_for(owner_profile(target_roles=["Finance"], locations=["Remote"]))
    assert fin.accepts("VP Finance", "Remote - US")[0]
    assert "manager" in sourcing.search_terms([mgr]) and "manager" not in sourcing.search_terms([pm])


def test_regions_and_excluded_terms():
    apac = sourcing.target_for(owner_profile(locations=["APAC"], relocating=False, work_auth={}))
    assert apac.accepts("Director, Sales", "Singapore")[0] and apac.accepts("Director, Sales", "Tokyo, Japan")[0]
    assert not apac.accepts("Director, Sales", "New York, NY")[0]  # no US interest stated
    assert not apac.accepts("Director, Sales", "London, UK")[0]
    ex = sourcing.target_for(owner_profile(excluded_title_terms=["Associate"]))
    assert not ex.accepts("Associate Director, Partnerships", "New York, NY")[0]


def test_role_pattern_words():
    p, built = sourcing.role_pattern("Head of Partnerships")
    assert not built and p.search("Director, Partner Management")
    p, built = sourcing.role_pattern("Partnerships")
    assert built
    p, built = sourcing.role_pattern("Revenue Operations")
    assert p.search("Director of Revenue Operations") and not p.search("Director of Revenue")


def test_discovery_report_per_user(client):
    from app.db import SessionLocal
    from app.models import Posting, User

    with SessionLocal() as db:
        before = sourcing.discovery_report(db)
        users = [User(email=f"disc{i}@example.com", password_hash="x", name=f"Disc {i}") for i in (1, 2)]
        db.add_all(users)
        db.flush()
        db.add_all([Profile(user_id=users[0].id, target_roles=["Basket Weaving"], locations=["New York, NY"], min_level="Director"),
                    Profile(user_id=users[1].id, target_roles=["Quantum Gardening"], locations=["Singapore"], min_level="Director")])
        db.add_all([Posting(company="RptCo1", title="Director of Basket Weaving", url="https://x.example/r1", location="New York, NY", status="open", read_check={}),
                    Posting(company="RptCo2", title="VP Basket Weaving", url="https://x.example/r2", location="Remote - US", status="open", read_check={}),
                    Posting(company="RptCo2", title="Head of Basket Weaving", url="https://x.example/r3", location="", status="unverified", read_check={}),
                    Posting(company="RptCo3", title="Director, Quantum Gardening", url="https://x.example/r4", location="Singapore", status="open", read_check={}),
                    Posting(company="RptCo3", title="Director, Quantum Gardening", url="https://x.example/r5", location="New York, NY", status="open", read_check={}),
                    Posting(company="RptCo4", title="Janitor", url="https://x.example/r6", location="New York, NY", status="open", read_check={})])
        db.commit()
        rep = sourcing.discovery_report(db)
        by = {u["user_id"]: u for u in rep["users"]}
        assert by[users[0].id]["postings"] == 3 and by[users[0].id]["companies"] == 2
        assert by[users[1].id]["postings"] == 1 and by[users[1].id]["companies"] == 1  # Singapore only: the New York one is outside his locations
        assert rep["matched_by_no_user"] == before["matched_by_no_user"] + 2  # RptCo3 in New York (outside his locations) and the janitor
        assert "concentration" in rep and rep["concentration"]["open"] >= 5
        db.query(Posting).filter(Posting.company.like("RptCo%")).delete(synchronize_session=False)
        for u in users:
            db.delete(u)
        db.commit()


# ---- duplicates --------------------------------------------------------------------------------------------------------

def job(**kw):
    base = dict(title="Director, Partnerships", url="https://job-boards.greenhouse.io/dupco/jobs/7654321", location="New York, NY",
                description="Lead partnerships with publishers.", remote="unstated", pay="", posted="2026-12-01")
    base.update(kw)
    return base


def test_job_id_shapes():
    assert sourcing.job_id("https://acme.com/careers?gh_jid=7654321") == "7654321"
    assert sourcing.job_id("https://jobs.lever.co/acme/0a1b2c3d-1111-2222-3333-444455556666") == "0a1b2c3d-1111-2222-3333-444455556666"
    assert sourcing.job_id("https://jobs.ashbyhq.com/acme/0a1b2c3d-1111-2222-3333-444455556666/application") == "0a1b2c3d-1111-2222-3333-444455556666"
    assert sourcing.job_id("https://jobs.smartrecruiters.com/Acme/743999001234-director-partnerships") == "743999001234"
    assert sourcing.job_id("https://apply.workable.com/acme/j/A1B2C3D4E5/") == "a1b2c3d4e5"
    assert sourcing.job_id("https://acme.wd5.myworkdayjobs.com/Site/job/Santa-Clara-CA/Director_JR1999001") == "jr1999001"
    assert sourcing.job_id("https://acme.com/about") is None


def test_same_job_from_web_and_board_is_stored_once(client):
    from app.db import SessionLocal
    from app.models import Posting

    with SessionLocal() as db:
        db.add_all([Posting(company="DupCo", title="Director, Partnerships", url="https://dupco.com/careers/open?gh_jid=7654321",
                            location="New York, NY", status="unverified", source="web", first_seen="2026-12-01", read_check={}),
                    Posting(company="DupCo", title="Head of Ad Sales", url="https://dupco.com/careers/ads-lead", location="",
                            status="unverified", source="web", first_seen="2026-12-01", read_check={})])
        db.commit()
        assert sourcing.upsert(db, "DupCo", "greenhouse", job(), "2026-12-14") in ("changed", "same")  # matched by job id
        assert sourcing.upsert(db, "DupCo", "ashby", job(title="Head of Ad Sales", url="https://jobs.ashbyhq.com/dupco/0a1b2c3d-1111-2222-3333-444455556666",
                                                         location="Remote - US"), "2026-12-14") in ("changed", "same")  # by company + title
        rows = db.query(Posting).filter(Posting.company == "DupCo").all()
        assert len(rows) == 2 and all(r.status == "open" and r.content_hash for r in rows)
        assert {r.source for r in rows} == {"greenhouse", "ashby"}
        db.query(Posting).filter(Posting.company == "DupCo").delete()
        db.commit()


def test_same_job_on_two_boards_is_stored_once(client):
    from app.db import SessionLocal
    from app.models import Posting

    with SessionLocal() as db:
        assert sourcing.upsert(db, "TwoCo", "greenhouse", job(url="https://job-boards.greenhouse.io/twoco/jobs/1111111"), "2026-12-14") == "new"
        # same company, text and location on a second board
        assert sourcing.upsert(db, "TwoCo", "workday", job(url="https://twoco.wd1.myworkdayjobs.com/Site/job/NY/Dir_JR300001"), "2026-12-14") == "duplicate"
        # different location, same text: a different job
        assert sourcing.upsert(db, "TwoCo", "workday", job(url="https://twoco.wd1.myworkdayjobs.com/Site/job/SF/Dir_JR300002", location="San Francisco, CA"), "2026-12-14") == "new"
        # same board, same text and location, different requisition: kept as two postings
        assert sourcing.upsert(db, "TwoCo", "greenhouse", job(url="https://job-boards.greenhouse.io/twoco/jobs/2222222"), "2026-12-14") == "new"
        # same job id on another board's URL form
        assert sourcing.upsert(db, "TwoCo", "lever", job(url="https://jobs.lever.co/twoco/1111111", description="Different words"), "2026-12-14") in ("new", "duplicate")
        assert db.query(Posting).filter(Posting.company == "TwoCo").count() in (3, 4)
        # the first posting stays with the board that stored it
        first = db.query(Posting).filter(Posting.url.like("%twoco/jobs/1111111")).one()
        assert first.source == "greenhouse"
        db.query(Posting).filter(Posting.company == "TwoCo").delete()
        db.commit()


def test_web_find_already_stored_is_not_added_again(client, monkeypatch):
    from app import matches
    from app.db import SessionLocal
    from app.models import Posting

    with SessionLocal() as db:
        db.add(Posting(company="WebCo", title="VP, Business Development", url="https://webco.com/jobs/9998887", location="Remote - US",
                       status="open", source="greenhouse", read_check={}))
        db.commit()
        res = {"results": [
            {"url": "https://boards.example.com/webco?gh_jid=9998887", "title": "VP, Business Development", "company": "WebCo",
             "location": "Remote - US", "seen_in_search": True},
            {"url": "https://other.example.com/webco-bd", "title": "VP Business Development", "company": "WebCo", "location": "Remote - US",
             "seen_in_search": True}]}
        monkeypatch.setattr(matches, "web_search", lambda *a, **k: res)
        out = sourcing.run_web(db, None, "", only_roles=False)
        assert db.query(Posting).filter(Posting.company == "WebCo").count() == 1
        assert out["added_unverified"] == 0 or db.query(Posting).filter(Posting.company == "WebCo", Posting.status == "unverified").count() == 0
        db.query(Posting).filter(Posting.company == "WebCo").delete()
        db.commit()


# ---- verification script -----------------------------------------------------------------------------------------------

def test_verify_script(client, monkeypatch, tmp_path, capsys):
    import importlib.util
    from pathlib import Path

    from app.db import SessionLocal
    from app.models import Board, Posting

    path = Path(__file__).resolve().parents[2] / "scripts" / "verify_boards.py"
    spec = importlib.util.spec_from_file_location("verify_boards", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def h(req):
        if "good-co" in str(req.url):
            return httpx.Response(200, json=RC)
        if "empty-co" in str(req.url):
            return httpx.Response(200, json={"offers": []})
        return httpx.Response(404, json={})

    with SessionLocal() as db:
        isolate_boards(db, monkeypatch, tmp_path)
        db.add_all([Board(ats="recruitee", slug=s, company=c) for s, c in
                    (("good-co", "GoodCo"), ("empty-co", "EmptyCo"), ("gone-co", "GoneCo"))])
        db.commit()
    real = httpx.Client
    monkeypatch.setattr(mod.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(h)))
    assert mod.main(["--deactivate-failed", "--emit-seed", "--drop-failed"]) == 0
    cap = capsys.readouterr()
    seed = json.loads(cap.out)
    assert {(b["slug"], b["verified"]) for b in seed if b["slug"].endswith("-co")} == {("good-co", True), ("empty-co", False)}
    assert "HTTP 404" in cap.err and "before:" in cap.err and "after:" in cap.err and "verified: 1; failed: 1; empty answer: 1" in cap.err
    with SessionLocal() as db:
        rows = {b.slug: b for b in db.query(Board).filter(Board.slug.like("%-co"))}
        assert rows["good-co"].verified and not rows["empty-co"].verified and not rows["gone-co"].verified
        assert rows["gone-co"].active is False and rows["empty-co"].active is True
        db.query(Posting).filter(Posting.company == "GoodCo").delete()
        db.query(Board).filter(Board.slug.like("%-co")).delete(synchronize_session=False)
        db.query(Board).update({"active": True})
        db.commit()
