#!/bin/sh
# Publish ops/health/latest.json (numbers only) to origin main so the weekly audit, which cannot reach this Mac,
# can read app health from the repo. Commits ONLY that file; never forces; quiet when nothing changed.
cd "$(dirname "$0")/.." || exit 0
F=ops/health/latest.json
[ -f "$F" ] || exit 0
[ "$(git rev-parse --abbrev-ref HEAD 2>/dev/null)" = "main" ] || exit 0
git diff --quiet -- "$F" && [ -z "$(git ls-files --others --exclude-standard -- "$F")" ] && exit 0
git add -- "$F"
git commit -q -m "ops: app health $(date -u +%Y-%m-%dT%H:%MZ)" -- "$F" || exit 0
git pull -q --rebase --autostash origin main >/dev/null 2>&1 || { echo "publish_health: pull failed; will retry next run" >&2; exit 0; }
git push -q origin HEAD:main || echo "publish_health: push failed; will retry next run" >&2
exit 0
