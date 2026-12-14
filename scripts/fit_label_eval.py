#!/usr/bin/env python3
"""Measure the requirement reader (reader v2) against hand-labeled postings (B01). Run on the Mac from the repo folder:

    python3 scripts/fit_label_eval.py [labels.json]

Default labels: backend/seed/fit_labeled_postings.json (14 synthetic postings). The backlog target is 50 real labeled
postings in the same format: {"postings": [{"id", "title", "description", "expected": [{"quote", "kind", "tag"}]}]}.
It runs itself inside the api container, makes one real model read per posting (cost goes to the usage log as for the
daily reader, agent "reader"), and prints precision / recall of requirements matched by quote, agreement on required /
preferred and on the taxonomy tag, quotes dropped, escalations and cost per posting. Nothing is written to postings.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def host() -> None:
    root = Path(__file__).resolve().parents[1]
    for d in ("/Applications/Docker.app/Contents/Resources/bin", str(Path.home() / ".docker/bin"), "/usr/local/bin",
              "/opt/homebrew/bin"):
        if (Path(d) / "docker").exists():
            os.environ["PATH"] = f"{d}:{os.environ.get('PATH', '')}"
    if not shutil.which("docker"):
        sys.exit("docker not found")
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "backend" / "seed" / "fit_labeled_postings.json"
    json.loads(src.read_text())  # fail early on a malformed file
    subprocess.run(["docker", "compose", "cp", str(src), "api:/tmp/fit_labels.json"], cwd=root, check=True)
    out = subprocess.run(["docker", "compose", "exec", "-T", "api", "python", "-", "--inside", "/tmp/fit_labels.json"],
                         cwd=root, stdin=open(__file__), text=True)
    sys.exit(out.returncode)


def inside(path: str) -> None:
    sys.path.insert(0, "/app" if Path("/app/app").exists() else str(Path(__file__).resolve().parents[1] / "backend"))
    from datetime import datetime, timezone

    from app.agents import requirements as rq
    from app.db import SessionLocal
    from app.llm import llm_available

    if not llm_available():
        sys.exit("No Anthropic API key in the api container (.env): the real reader cannot run.")
    postings = json.loads(Path(path).read_text())["postings"]
    start = datetime.now(timezone.utc)
    rows, dropped, escalated = [], 0, 0
    print(f"Reader v{rq.READER_VERSION}: {len(postings)} labeled postings\n")
    for p in postings:
        rec = rq.read_posting(p["title"], p["description"])
        c = rq.compare(rec["items"], p["expected"])
        rows.append(c)
        dropped += rec["dropped"]
        escalated += bool(rec["escalated"])
        print(f"  {p.get('id', p['title'])[:40]:<40} found {c['tp']}/{len(p['expected'])}, extra {c['fp']}, "
              f"kind ok {c['kind_ok']}, tag ok {c['tag_ok']}, quotes dropped {rec['dropped']}"
              + (f", escalated: {rec['escalated']}" if rec["escalated"] else "") + f" ({rec['mode']})")
    s = rq.summarize(rows)
    with SessionLocal() as db:
        cost = rq._reader_cost_since(db, start)
    print(f"\nPrecision {s['precision']}  Recall {s['recall']}  (matched by quote: one contains the other, or half the words)")
    print(f"Required / preferred agreement {s['kind_agreement']}  Tag agreement {s['tag_agreement']}  (over matched requirements)")
    print(f"Quotes dropped {dropped}; postings escalated {escalated} of {len(postings)}")
    print(f"Cost ${cost:.4f} total, ${cost / len(postings):.5f} per posting (usage_log, agent 'reader', since start)")


if __name__ == "__main__":
    if "--inside" in sys.argv:
        inside(sys.argv[sys.argv.index("--inside") + 1])
    else:
        host()
