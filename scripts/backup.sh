#!/bin/sh
# Nightly database backup: pg_dump through docker compose into backups/ (gzip), keeping the newest 14.
# backups/ is in .gitignore and never committed. Called by scripts/update.sh.
cd "$(dirname "$0")/.." || exit 1
. scripts/_docker_path.sh
mkdir -p backups
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="backups/career_intel-$STAMP.sql.gz"
# dump to a plain file first: a failed pg_dump must not pass as a small valid gzip
if docker compose exec -T db pg_dump -U career career_intel > "$OUT.sql.tmp" \
   && tail -c 200 "$OUT.sql.tmp" | grep -q "PostgreSQL database dump complete" \
   && gzip -c "$OUT.sql.tmp" > "$OUT.tmp"; then
  rm -f "$OUT.sql.tmp"
  mv "$OUT.tmp" "$OUT"
  echo "backup ok: $OUT"
else
  rm -f "$OUT.tmp" "$OUT.sql.tmp"
  echo "backup FAILED" >&2
  exit 1
fi
# keep the newest 14
ls -1t backups/career_intel-*.sql.gz 2>/dev/null | awk 'NR>14' | while read -r f; do rm -f "$f"; done
exit 0
