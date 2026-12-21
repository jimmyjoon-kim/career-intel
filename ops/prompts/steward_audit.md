# Scheduled task: Career Intel weekly steward audit

Where it runs: Claude cloud scheduled task. Schedule: Mondays 14:53 Asia/Seoul (`CRON_TZ=Asia/Seoul 53 14 * * 1`).
Model: claude-opus-5-5. Needs: push access to the GitHub repo. Recorded 2026-12-21 for handover; scheduled tasks do
not transfer between Claude accounts, so re-create it from this text.

Change from the task as it ran until 2026-12-21: step 2a now reads `ops/health/latest.json` from the repo (the cloud
cannot reach the Mac's address; `ops/steward.md` already said so and overrode the old step).

---

Weekly steward audit for the Career Intel app. Fresh session with no memory; follow exactly. You are the AUDITOR, not
the builder: read stored outputs only, change no application code, and never merge or deploy.

STEP 1 — CONTEXT. Attach the private GitHub repo <owner>/career-intel with push access, clone it, and read in this
order: ops/steward.md (your mandate; it overrides anything below if they differ), ops/decisions.md (owner decisions:
never re-ask these), ops/backlog.md, ops/model-changelog.md, the newest file in ops/audits/ (if any), docs/model.md
section 0 (scoring guideline), 3b and 3c.

STEP 2 — FACTS (numbers only, no judgment yet).
a) Health: read ops/health/latest.json in the repo and the "ops: app health" commits of the last 7 days (one file per
day in git history). Record overall color, each check with ok / value / expected / failed_runs, and the live commit.
If the file is older than 48 hours, record "app health unknown" as a severity-1 finding (the Mac may be off or the
update job failing) and continue with the repo.
b) Code: git log since the date of the last audit file (or the last 7 days): list commits; flag any commit that
touches backend/app/v2/model.py, backend/app/scoring.py, backend/app/v2/market.py, backend/app/v2/reader.py,
backend/app/agents/requirements.py or W_EXPERT / weights without a new row in ops/model-changelog.md; compare the
live commit with origin/main (a difference other than health-file commits = finding).
c) Tests: if GitHub Actions results are visible with gh (gh run list --limit 5), record pass/fail of the latest run
on main; otherwise say "not visible".
d) Backlog: for every item marked done or in progress, check its "done when" against the facts above; an item you
cannot verify stays open.

STEP 3 — AUDIT REPORT. Write ops/audits/<YYYY-MM-DD>.md (American spelling, short bullets, facts labeled verified /
unverified; no invented numbers or probabilities): status color and the counts behind it; failed checks with value vs
expected and how many of the last 7 days each failed; code changes of the week and any scoring change lacking a
changelog row or before/after table; backlog items verified done; new findings. Then update ops/backlog.md: add new
findings as rows (id, source, finding, impact 1-5, confidence 0-1, effort 1-5, rank = impact x confidence / effort,
owner? Y/N, done when, status) and re-rank. Do not delete rows.

STEP 4 — COUNCIL TRIGGERS. State which of these fired this week, with the number that fired it (do not run a council
yourself; only report): model version changed; a severity-1 scoring check failed (score_drift_same_model,
privacy_no_personal_fields); outcomes_recorded crossed 30 or 100; peer counts crossed 150 / 250 / 400 holders read at
hire.

STEP 5 — SAVE. Commit only files under ops/ on main with message "ops: weekly steward audit <date>" and push. If the
push fails, put the report in your final reply and say the push failed and why.

STEP 6 — OWNER NOTE. Final reply, at most 5 short lines: (1) status color and the counts behind it; (2) what changed
this week; (3) top 3 backlog items by rank; (4) decisions waiting for the owner (only items marked owner? Y that are
next); (5) council triggers fired, or "none". Facts only. Do not write to memory, Google Drive, Docs, Gmail, Slack or
any other connected app, and do not contact anyone.
