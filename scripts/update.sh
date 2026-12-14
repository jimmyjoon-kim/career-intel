#!/bin/sh
# Daily update on the Mac (launchd, 05:30): pull, rebuild when the commit changed, record the live commit,
# back up the database, run the health check, publish ops/health/latest.json. Works in /bin/sh and zsh.
cd "$(dirname "$0")/.." || exit 1
. scripts/_docker_path.sh
mkdir -p inbox backups
BEFORE="$(git rev-parse HEAD)"
git pull -q --rebase --autostash origin main || { git rebase --abort >/dev/null 2>&1; echo "update: git pull failed"; exit 1; }
AFTER="$(git rev-parse HEAD)"
export GIT_COMMIT="$AFTER"
if [ "$BEFORE" != "$AFTER" ] || ! docker compose ps -q api | grep -q .; then
  docker compose up -d --build >> backups/update.log 2>&1 || { echo "update: docker compose failed"; exit 1; }
  sleep 10
fi
# the api reads GIT_COMMIT first, then this file (so a container started without the variable still reports it)
echo "$AFTER" > inbox/live_commit.txt
sh scripts/backup.sh || true
docker compose exec -T api python -c "
from app.db import SessionLocal
from app.agents import health
with SessionLocal() as db:
    r = health.run(db, None)
    print('health:', r['checks'], 'checks; failed:', r['failed'])
" || echo "update: health run failed"
sh scripts/publish_health.sh
