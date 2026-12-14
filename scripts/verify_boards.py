"""Calls every employer job board once and records which ones answer.

Run on the Mac, inside the api container (the script is sent in on standard input; the container does not hold scripts/):

  docker compose exec -T api python - < scripts/verify_boards.py
  docker compose exec -T api python - --deactivate-failed < scripts/verify_boards.py
  docker compose exec -T api python - --no-ingest --only workday < scripts/verify_boards.py
  docker compose exec -T api python - --emit-seed < scripts/verify_boards.py > backend/seed/ats_boards.json 2> verify.log

For each board it prints: ats, slug, company, HTTP result, postings listed, postings kept for at least one user.
A board is marked verified (database column boards.verified) when it answers with HTTP 200 and lists at least one posting.
Options:
  --no-ingest         only check the boards; store no postings (the "after" share is then not measured)
  --deactivate-failed switch off boards that failed (active = false); a switched-off board is never re-added by the seed
  --only ATS          check one board type only (greenhouse, lever, ashby, smartrecruiters, workable, workday, recruitee)
  --emit-seed         write the seed file to standard output (every board with its verified flag); the report then
                      goes to standard error
  --drop-failed       with --emit-seed: leave out boards that failed (an empty answer is kept)
Uses the public employer board endpoints only. About 0.4 seconds between requests; one request per board for most types.
"""

from __future__ import annotations

import json
import sys
from datetime import date

import httpx
from sqlalchemy import select

from app.agents import sourcing
from app.agents import sources_common as sc
from app.db import SessionLocal, init_db
from app.models import Board


def main(argv: list[str]) -> int:
    ingest = "--no-ingest" not in argv
    deactivate = "--deactivate-failed" in argv
    emit = "--emit-seed" in argv
    drop = "--drop-failed" in argv
    only = argv[argv.index("--only") + 1] if "--only" in argv else None
    out = sys.stderr if emit else sys.stdout

    def say(*a):
        print(*a, file=out, flush=True)

    init_db()
    client = httpx.Client(timeout=sc.REQUEST_TIMEOUT, headers={"User-Agent": "career-intel/1.0 (board check)"}, follow_redirects=True)
    rows, tally = [], sourcing.new_tally()
    with SessionLocal() as db:
        added = sourcing.seed_boards(db)
        say(f"seed: {added} boards added to the database")
        before = sourcing.concentration(db)
        say(f"before: {before['open']} open postings, {before['companies']} companies, largest {before['largest']} "
            f"{before['largest_count']}/{before['open']} = {before['share']:.1%}")
        targets = sourcing.build_targets(db)
        terms = sourcing.search_terms(targets)
        today = date.today().isoformat()
        q = select(Board).where(Board.removed.is_(False)).order_by(Board.ats, Board.company)
        if only:
            q = q.where(Board.ats == only)
        boards = list(db.scalars(q))
        say(f"{'ats':16} {'slug':40} {'company':28} {'result':14} {'listed':>6} {'kept':>5}")
        for b in boards:
            if not b.active and not only:
                continue
            res = sourcing.read_board(db, client, b, targets, terms, today, tally, ingest=ingest)
            b.verified = bool(res["ok"] and res["listed"] > 0)
            result = res["http"] if not res["ok"] else ("HTTP 200" if res["listed"] else "HTTP 200 (empty)")
            if deactivate and not res["ok"]:
                b.active = False
            db.commit()
            rows.append({"ats": b.ats, "slug": b.slug, "company": b.company, "verified": b.verified, "result": result,
                         "failed": not res["ok"]})
            say(f"{b.ats:16} {b.slug[:40]:40} {b.company[:28]:28} {result:14} {res['listed']:>6} {res['kept']:>5}")
            sc.pause()
        ok = sum(1 for r in rows if r["verified"])
        failed = sum(1 for r in rows if r["failed"])
        say(f"\nboards checked: {len(rows)}; verified: {ok}; failed: {failed}; empty answer: {len(rows) - ok - failed}"
            + (f"; switched off: {failed}" if deactivate else ""))
        if ingest:
            say(f"postings: {tally['new']} new, {tally['changed']} changed, {tally['same']} same, {tally['duplicate']} duplicates, "
                f"{tally['closed']} closed; boards with a page-capped read: {len(tally['truncated'])}")
            after = sourcing.concentration(db)
            say(f"after: {after['open']} open postings, {after['companies']} companies, largest {after['largest']} "
                f"{after['largest_count']}/{after['open']} = {after['share']:.1%} (health limit 15%)")
        else:
            say("after: not measured (--no-ingest)")
        rep = sourcing.discovery_report(db)
        for u in rep["users"]:
            say(f"user {u['user_id']}: {u['postings']} matching postings at {u['companies']} companies; roles {', '.join(u['roles']) or 'default commercial'}")
        if emit:
            by = {(r["ats"], r["slug"].lower()): r for r in rows}
            seed = [{"ats": b.ats, "slug": b.slug, "company": b.company,
                     "verified": bool(by.get((b.ats, b.slug.lower()), {}).get("verified", b.verified))}
                    for b in db.scalars(select(Board).where(Board.removed.is_(False)).order_by(Board.ats, Board.company))
                    if not (drop and by.get((b.ats, b.slug.lower()), {}).get("failed"))]
            print(json.dumps(seed, indent=1, ensure_ascii=False))
    client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
