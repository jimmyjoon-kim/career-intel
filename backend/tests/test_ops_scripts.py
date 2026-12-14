"""scripts/publish_health.sh commits and pushes only ops/health/latest.json, and is quiet when nothing changed."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _git(cwd, *a):
    return subprocess.run(["git", "-c", "user.email=t@example.com", "-c", "user.name=t", *a], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout


@pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")
def test_publish_health_commits_only_the_health_file(tmp_path):
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "clone", "-q", str(origin), str(work))
    _git(work, "checkout", "-q", "-b", "main")
    _git(work, "config", "user.email", "t@example.com"), _git(work, "config", "user.name", "t")  # CI runners have no git identity
    (work / "scripts").mkdir()
    shutil.copy(ROOT / "scripts" / "publish_health.sh", work / "scripts" / "publish_health.sh")
    (work / "ops" / "health").mkdir(parents=True)
    (work / "other.txt").write_text("a")
    (work / "ops" / "health" / "latest.json").write_text('{"n": 1}\n')
    _git(work, "add", "."), _git(work, "commit", "-q", "-m", "init"), _git(work, "push", "-q", "origin", "main")
    (work / "other.txt").write_text("local change not to publish")
    (work / "ops" / "health" / "latest.json").write_text('{"n": 2}\n')
    run = lambda: subprocess.run(["sh", "scripts/publish_health.sh"], cwd=work, capture_output=True, text=True)
    r = run()
    assert r.returncode == 0 and r.stdout == "" and r.stderr == ""
    assert _git(work, "show", "--name-only", "--format=", "HEAD").split() == ["ops/health/latest.json"]
    assert _git(origin, "log", "--format=%s", "-1", "main").startswith("ops: app health")
    assert "other.txt" in _git(work, "status", "--porcelain")  # local change left alone
    head = _git(work, "rev-parse", "HEAD")
    assert run().returncode == 0 and _git(work, "rev-parse", "HEAD") == head  # nothing changed: no new commit
