#!/usr/bin/env python3
"""Job fit v1 vs v2 on live data (B02). Run on the Mac from the repo folder:

    python3 scripts/fit_before_after.py [--email you@example.com]

It runs itself inside the api container (docker compose exec), scores every open posting for the owner profile (the
first admin account, or --email) under fit v1 and fit v2, prints the distribution and the 15 largest moves with the
reason, and writes the full table to backups/fit_before_after_<date>.md. Read-only: nothing in the database changes.
The api container must run the branch with reader v2 / fit v2; postings not yet re-read by reader v2 show the same
fit under both (v2 falls back to v1 for them), and their count is printed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

MARK = "=====MARKDOWN====="


def host() -> None:
    root = Path(__file__).resolve().parents[1]
    for d in ("/Applications/Docker.app/Contents/Resources/bin", str(Path.home() / ".docker/bin"), "/usr/local/bin",
              "/opt/homebrew/bin"):
        if (Path(d) / "docker").exists():
            os.environ["PATH"] = f"{d}:{os.environ.get('PATH', '')}"
    if not shutil.which("docker"):
        sys.exit("docker not found")
    out = subprocess.run(["docker", "compose", "exec", "-T", "api", "python", "-", "--inside", *sys.argv[1:]],
                         cwd=root, stdin=open(__file__), capture_output=True, text=True)
    if out.returncode:
        sys.exit(out.stderr or out.stdout)
    console, _, md = out.stdout.partition(MARK)
    print(console)
    (root / "backups").mkdir(exist_ok=True)
    f = root / "backups" / f"fit_before_after_{datetime.now():%Y-%m-%d_%H%M}.md"
    f.write_text(md.lstrip())
    print(f"Table written to {f.relative_to(root)}")


def quartiles(xs: list[float]) -> str:
    if not xs:
        return "no postings with a number"
    s = sorted(xs)
    q = lambda f: s[min(len(s) - 1, int(round(f * (len(s) - 1))))]  # noqa: E731
    return (f"n {len(s)} | min {s[0]:.1f} | q1 {q(0.25):.1f} | median {q(0.5):.1f} | q3 {q(0.75):.1f} | "
            f"max {s[-1]:.1f} | at 100: {sum(1 for x in s if x >= 99.95)}")


def inside(args: list[str]) -> None:
    sys.path.insert(0, "/app" if Path("/app/app").exists() else str(Path(__file__).resolve().parents[1] / "backend"))
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import User
    from app.services import evaluate

    email = args[args.index("--email") + 1] if "--email" in args else None
    with SessionLocal() as db:
        q = select(User).where(User.email == email) if email else select(User).where(User.is_admin).order_by(User.id)
        user = db.scalars(q).first()
        if not user or not user.profile:
            sys.exit("owner profile not found (pass --email)")
        res = {}
        for v in ("v1", "v2"):
            os.environ["FIT_VERSION"] = v
            res[v] = {r["posting"].id: r for r in evaluate(db, user)["rows"] if r["posting"].status == "open"}
        os.environ.pop("FIT_VERSION", None)

    def fit(r: dict) -> float | None:
        return None if r.get("not_read") else round(100 * r["weighted_score"], 1)

    def why_v1(r: dict) -> str:
        return (f"v1: {len(r.get('tags') or [])} tags, {len(r['hard_gaps'])} common-minimum gaps"
                + (", not read" if r.get("not_read") else ""))

    rows = []
    for pid, r1 in res["v1"].items():
        r2 = res["v2"][pid]
        p = r1["posting"]
        f1, f2 = fit(r1), fit(r2)
        rows.append({"id": pid, "company": p.company, "title": p.title, "screen": "pass" if r1["gate_pass"] else
                     ("screened out" if r1["hard_reasons"] else "worth a look"), "v1": f1, "v2": f2,
                     "rank_v1": round(100 * r1["rank_score"], 1), "rank_v2": round(100 * r2["rank_score"], 1),
                     "move": (f2 - f1) if f1 is not None and f2 is not None else None,
                     "reread": r2.get("fit_version") == "v2",
                     "reason": f"{why_v1(r1)}; v2: {r2.get('fit_summary') or r2.get('fit_note', '')}"})
    rows.sort(key=lambda x: (x["v2"] is None, -(x["v2"] or 0)))
    rr = sum(1 for x in rows if x["reread"])
    print(f"Owner: user {user.id}. Open postings: {len(rows)}; read by reader v2 (scored by fit v2): {rr}; "
          f"not yet re-read (v2 = v1): {len(rows) - rr}.")
    print("Requirement match (0-100, before market fit):")
    print("  v1:", quartiles([x["v1"] for x in rows if x["v1"] is not None]))
    print("  v2:", quartiles([x["v2"] for x in rows if x["v2"] is not None]))
    print(f"  no number: v1 {sum(1 for x in rows if x['v1'] is None)}, v2 {sum(1 for x in rows if x['v2'] is None)}")
    moved = sorted((x for x in rows if x["move"] is not None), key=lambda x: -abs(x["move"]))
    print(f"  moved by more than 3 points: {sum(1 for x in moved if abs(x['move']) > 3)} of {len(moved)}")
    print("\n15 largest moves:")
    for x in moved[:15]:
        print(f"  {x['move']:+6.1f}  {x['v1']:5.1f} -> {x['v2']:5.1f}  {x['company']} | {x['title']}\n          {x['reason']}")
    print("\nEvery open posting (v1 -> v2, screen):")
    for x in rows:
        print(f"  {x['id']:>6} {str(x['v1']):>6} -> {str(x['v2']):>6}  {x['screen']:<13} {x['company']} | {x['title']}")

    print(MARK)
    print(f"# Job fit v1 vs v2 ({datetime.now():%Y-%m-%d %H:%M})\n")
    print(f"Open postings {len(rows)}; read by reader v2 {rr}. Requirement match before market fit; rank includes market fit.\n")
    print(f"- v1: {quartiles([x['v1'] for x in rows if x['v1'] is not None])}")
    print(f"- v2: {quartiles([x['v2'] for x in rows if x['v2'] is not None])}\n")
    print("| id | company | title | screen | v1 | v2 | move | rank v1 | rank v2 | reason |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    clean = lambda s: str(s).replace("|", "/")  # noqa: E731
    for x in rows:
        mv = "" if x["move"] is None else f"{x['move']:+.1f}"
        print(f"| {x['id']} | {clean(x['company'])} | {clean(x['title'])} | {x['screen']} | {x['v1']} | {x['v2']} | "
              f"{mv} | {x['rank_v1']} | {x['rank_v2']} | {clean(x['reason'])} |")


if __name__ == "__main__":
    if "--inside" in sys.argv:
        inside(sys.argv[sys.argv.index("--inside") + 1:])
    else:
        host()
