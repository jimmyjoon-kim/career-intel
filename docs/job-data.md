# Job data

Postings come from public employer job-board endpoints and, for employers without a readable board, from a capped weekly
web search. Nothing here signs in to a site, and LinkedIn, Indeed and Glassdoor are not read.

## Sources

| Board type | Endpoint | Slug | Returns | Limits |
|---|---|---|---|---|
| greenhouse | `boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true` | board token | every posting with full text, location, updated date | no search; one call |
| lever | `api.lever.co/v0/postings/{slug}?mode=json` | company | every posting with text, location, pay range, created date | no search; one call |
| ashby | `api.ashbyhq.com/posting-api/job-board/{slug}` | board name | every posting with text, location, pay summary, published date | no search; one call |
| smartrecruiters | `api.smartrecruiters.com/v1/companies/{slug}/postings?q=` and `/postings/{id}` | company id (case matters) | list with location and release date; text from the second call | search by title word; 100 per page |
| workable | `apply.workable.com/api/v3/accounts/{slug}/jobs` (POST) and `/api/v2/accounts/{slug}/jobs/{shortcode}` | account | list with location, remote flag, published date; text from the second call | search by title word; paged by token |
| workday | `{tenant}.{wdN}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs` (POST) and the posting path | `tenant\|wdN\|site` | list with location text; text and start date from the second call | search by title word; 20 per page; posted date is relative in the list, so it is stored only from the detail call |
| recruitee | `{slug}.recruitee.com/api/offers/` | company | every published offer with text | no search; one call |
| web search | Claude web search, capped monthly | | title, company, location, URL; stored as `unverified` | never counted as verified; marked stale after 30 days |

Every reader has a 25-second timeout, a pause of 0.4 seconds between requests, and a cap of 8 pages per search term.
A board that reaches the cap is marked "page cap reached" and its absent postings are not closed.
Boards that need a second request per posting (SmartRecruiters, Workable, Workday) fetch the text only for titles at least
one user's targets accept. Title words sent to search-capable boards: director, vice president, head of, general manager
(plus manager when any user's minimum level is below Director).

## What is kept

A posting is kept when it matches at least one user's own answers: target roles (title words), minimum level, locations and
regions (APAC, EMEA, Europe, LATAM, UK expand to their countries), the country-scope answer and excluded title words. A user
with no target roles gets the commercial Director+ screen (partnerships, sales, revenue, growth, advertising, strategy; finance,
legal, engineering and similar titles out). Unstated locations are kept for the reader. A country-scoped title is dropped
only when the user who would otherwise match it excluded country-scoped roles.
`sourcing.discovery_report(db)` gives, per user, the open postings and companies that match, plus the largest employer's share.

## Duplicates

One job is stored once. Matching uses the job id in the URL (Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Workday
forms), then company + title + location for web finds, and company + identical text + location for two boards. A web find
that a board now lists becomes that board's posting. A job on two boards stays with the board that stored it first.
Two postings on one board are never merged.

## Add an employer

1. Find the board URL on the employer's careers page. Greenhouse `job-boards.greenhouse.io/{slug}`, Lever `jobs.lever.co/{slug}`,
   Ashby `jobs.ashbyhq.com/{slug}`, SmartRecruiters `jobs.smartrecruiters.com/{Company}`, Workable `apply.workable.com/{slug}`,
   Workday `{tenant}.{wdN}.myworkdayjobs.com/{site}` (slug `tenant|wdN|site`), Recruitee `{slug}.recruitee.com`.
2. Add `{"ats": ..., "slug": ..., "company": ..., "verified": false}` to `backend/seed/ats_boards.json`. One display name per employer.
3. The next run adds it to the database. A board that was switched off (`active` false) or removed (`removed` true) is never added again.
   Boards seen in posting URLs are added too.

## Verification

The seed slugs are written from knowledge and are not confirmed from the build environment. On the Mac:

    docker compose exec -T api python - --deactivate-failed < scripts/verify_boards.py

The script calls each board once, prints type, slug, company, HTTP result, postings listed and postings kept, sets
`boards.verified` (true only for HTTP 200 with at least one posting), stores the postings, and prints the largest employer's
share of open postings before and after. `--emit-seed > backend/seed/ats_boards.json 2> verify.log` writes the seed file with
the verified flags; `--drop-failed` leaves out failures. An unverified board that fails is recorded as failed and never stops the run.
