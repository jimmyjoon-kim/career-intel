"""Ops health checks: live commit, heartbeats, backups, dispatcher, holders at hire, failed-run counting, published file."""
import json
import os
from datetime import datetime, timedelta, timezone

from app.agents import health
from app.config import get_settings
from app.db import SessionLocal
from app.models import HealthCheck, ReferenceProfile

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def _checks(tmp_path, monkeypatch, **env):
    monkeypatch.setattr(get_settings(), "inbox_dir", str(tmp_path / "inbox"))
    (tmp_path / "inbox").mkdir(exist_ok=True)
    for k in ("AUDITS_DIR", "BACKUPS_DIR", "HEALTH_DIR"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, str(v))
    with SessionLocal() as db:
        return {r["check_id"]: r for r in health.checks(db)}


def test_version_env_then_file(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "inbox_dir", str(tmp_path))
    monkeypatch.delenv("GIT_COMMIT", raising=False)
    assert health.version() == "unknown" or Path_exists_version()
    (tmp_path / "live_commit.txt").write_text("abcdef1234567890\n")
    if not Path_exists_version():
        assert health.version() == "abcdef123456"
        monkeypatch.setenv("GIT_COMMIT", "111111111111999")
        assert health.version() == "111111111111"  # the variable wins over the file


def Path_exists_version():
    from pathlib import Path
    return Path("/app/VERSION").exists()


def test_collector_heartbeat_parse(tmp_path):
    f = tmp_path / "research_lock.txt"
    assert health.collector_heartbeat(NOW, f)[0] is False
    f.write_text("done " + (NOW - timedelta(hours=3)).isoformat())
    assert health.collector_heartbeat(NOW, f)[0] is True
    f.write_text("done " + (NOW - timedelta(hours=30)).isoformat())
    assert health.collector_heartbeat(NOW, f)[0] is False
    f.write_text("running " + (NOW - timedelta(hours=1)).isoformat().replace("+00:00", "Z"))
    assert health.collector_heartbeat(NOW, f)[0] is True
    f.write_text("garbage")
    assert health.collector_heartbeat(NOW, f)[1] == "unreadable"


def test_audit_and_backup_checks(client, tmp_path, monkeypatch):
    res = _checks(tmp_path, monkeypatch, AUDITS_DIR=tmp_path / "nope", BACKUPS_DIR=tmp_path / "nope2")
    assert res["weekly_audit_heartbeat"]["ok"] and res["weekly_audit_heartbeat"]["value"] == "not visible"
    assert res["backup_age"]["ok"] and res["backup_age"]["value"] == "not visible"
    audits, backups = tmp_path / "audits", tmp_path / "backups"
    audits.mkdir(), backups.mkdir()
    res = _checks(tmp_path, monkeypatch, AUDITS_DIR=audits, BACKUPS_DIR=backups)
    assert not res["weekly_audit_heartbeat"]["ok"] and not res["backup_age"]["ok"]  # mounted but empty
    old = (datetime.now(timezone.utc) - timedelta(days=12)).date().isoformat()
    (audits / f"{old}.md").write_text("x")
    assert not _checks(tmp_path, monkeypatch, AUDITS_DIR=audits, BACKUPS_DIR=backups)["weekly_audit_heartbeat"]["ok"]
    (audits / f"{datetime.now(timezone.utc).date().isoformat()}.md").write_text("x")
    b = backups / "career_intel-20261214-053000.sql.gz"
    b.write_text("x")
    res = _checks(tmp_path, monkeypatch, AUDITS_DIR=audits, BACKUPS_DIR=backups)
    assert res["weekly_audit_heartbeat"]["ok"] and res["backup_age"]["ok"]
    t = (datetime.now(timezone.utc) - timedelta(hours=60)).timestamp()
    os.utime(b, (t, t))
    assert not _checks(tmp_path, monkeypatch, AUDITS_DIR=audits, BACKUPS_DIR=backups)["backup_age"]["ok"]


def test_collector_check_in_checks(client, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "peer_collection", True)
    res = _checks(tmp_path, monkeypatch)
    assert not res["collector_heartbeat"]["ok"]
    (tmp_path / "inbox" / "research_lock.txt").write_text("done " + datetime.now(timezone.utc).isoformat())
    assert _checks(tmp_path, monkeypatch)["collector_heartbeat"]["ok"]


def test_dispatcher_not_installed_is_information(client, tmp_path, monkeypatch):
    r = _checks(tmp_path, monkeypatch)["dispatcher_heartbeat"]
    assert r["ok"] and r["severity"] == 3 and r["value"] == "not installed"
    jobs = tmp_path / "inbox" / "jobs" / "pending"
    jobs.mkdir(parents=True)
    (jobs / "a.json").write_text("{}")
    r = _checks(tmp_path, monkeypatch)["dispatcher_heartbeat"]
    assert not r["ok"] and r["severity"] == 2  # a job waits and no heartbeat exists
    hb = tmp_path / "inbox" / "jobs" / "heartbeat.json"
    hb.write_text("{}")
    assert _checks(tmp_path, monkeypatch)["dispatcher_heartbeat"]["ok"]
    t = (datetime.now(timezone.utc) - timedelta(hours=2)).timestamp()
    os.utime(hb, (t, t))
    assert not _checks(tmp_path, monkeypatch)["dispatcher_heartbeat"]["ok"]
    (jobs / "a.json").unlink()
    assert _checks(tmp_path, monkeypatch)["dispatcher_heartbeat"]["ok"]  # stale but nothing waiting


def test_holders_at_hire_counts(client, tmp_path, monkeypatch):
    with SessionLocal() as db:
        db.add_all([ReferenceProfile(cluster="Partnerships", company=f"C{i}", features={"rv": 2}) for i in range(3)]
                   + [ReferenceProfile(cluster="Partnerships", company="X", features={})])
        db.commit()
        hh = health.holders_at_hire(db)
    assert hh["by_role"]["Partnerships"] == 3 and hh["total"] >= 3 and hh["next_council_trigger"] == 150
    r = _checks(tmp_path, monkeypatch)["holders_at_hire"]
    assert r["ok"] and r["severity"] == 3 and "Partnerships 3" in r["value"]
    with SessionLocal() as db:  # leave the shared test database as found
        db.query(ReferenceProfile).filter(ReferenceProfile.company.in_(["C0", "C1", "C2", "X"])).delete(synchronize_session=False)
        db.commit()


def test_failed_runs_count_one_per_day_and_latest_file(client, tmp_path, monkeypatch):
    monkeypatch.setenv("HEALTH_DIR", str(tmp_path))
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        db.query(HealthCheck).filter(HealthCheck.check_id == "t_multi").delete()
        for i in range(8):  # eight failures on one day
            db.add(HealthCheck(check_id="t_multi", ok=False, severity=2, value="v", threshold="t", at=(now - timedelta(days=1)).replace(hour=12, minute=i)))
        db.add(HealthCheck(check_id="t_multi", ok=False, severity=2, value="v", threshold="t", at=(now - timedelta(days=3)).replace(hour=12)))
        db.commit()
        st = health.status(db, 7)
        row = [c for c in st["checks"] if c["check"] == "t_multi"][0]
        assert row["failed_runs"] == 2 and row["failed_runs"] <= st["days"]
        p = health.write_latest(db)
        db.query(HealthCheck).filter(HealthCheck.check_id == "t_multi").delete()
        db.commit()
    data = json.loads(p.read_text())
    assert {"generated_at", "overall", "live_commit", "counts", "checks"} <= set(data)
    assert {"check", "ok", "value", "expected", "failed_runs", "severity"} <= set(data["checks"][0])
    assert "holders_at_hire" in data["counts"]
    text = p.read_text().lower()
    assert "@" not in text and "linkedin" not in text
