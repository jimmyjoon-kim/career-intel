# Scheduled task: hire research (peer collector)

Where it runs: Claude desktop app scheduled task on the Mac that hosts the app, with the app folder connected and a
browser already signed in to LinkedIn. Schedule: 05:40, 13:40 and 21:40 Asia/Seoul
(`CRON_TZ=Asia/Seoul 40 5,13,21 * * *`). Model: claude-opus-5-5 (set in the desktop app's task settings; the owner
approved a standard model on 2026-12-07, not yet changed). Recorded 2026-12-21 for handover; scheduled tasks do not
transfer between Claude accounts.

Read before re-creating it: LinkedIn's User Agreement prohibits automated access to profiles. The previous owner
decided on 2026-11-13 to continue at personal scale, on their own account. See docs/HANDOVER.md, "Data and privacy
rules". Replace <APP> below with the app folder on the new Mac (it was /Users/jimmykim/career-intel).

---

Hire research for the Career Intel app. Fresh session; follow exactly.

STEP L — ONE RUN AT A TIME. Read <APP>/inbox/research_lock.txt (missing = no lock). If it says "running <ISO time>"
and that time is less than 4 hours ago, reply "Another research run is in progress." and stop; use no other tools.
Otherwise, once STEP 0 finds work, overwrite it with "running <current ISO time>", and when you finish (or stop early
for any reason) overwrite it with "done <current ISO time>".

STEP 0 — DECIDE WHAT TO DO. Read <APP>/inbox/requests.json and <APP>/inbox/profile_requests.json (a missing file
means nothing pending). requests.json lists "pending" role families, each with "family", "have" (holders already
collected), "target" (30) and "title_keywords" (a regex of title words). profile_requests.json lists "pending" app
users' OWN profile links, each with "user_id" and "url".
- Skip any family for which a file <APP>/inbox/hires_<family-slug>_<today YYYY-MM-DD>.json already exists (collected
  earlier today, waiting to be read), and any family whose "have" is at least "target".
- If there are no profile links and no family to collect, reply "Nothing to do." and stop immediately. Use no other
  tools.
- Otherwise do every pending profile link (STEP P) first, then EVERY pending family (oldest first), writing each
  family's file as soon as that family is done, so progress is kept if the run stops.

STEP P — USER'S OWN PROFILE LINKS. These are app users asking to import their own LinkedIn profile (admin only since
2026-12-14). For each pending entry, with the browser (see STEP 2 rules: read-only, stop on any security check), open
<url>details/experience/ (wait about 9 seconds, scroll to the end) and copy the full experience text as displayed;
open <url>details/education/ and copy the entries one line per degree; copy the headline from <url>. Write
<APP>/inbox/self_<user_id>_<YYYY-MM-DD>.json (.tmp first, validate with python3 -m json.tool, then rename) as
{"kind": "self_profile", "user_id": <user_id>, "read_at": "<YYYY-MM-DD>", "headline": "<headline>",
"experience_text": "Experience\n<copied text>", "education_text": "<degree lines>"}. Do not include the URL, photo,
contacts or anything else. If the page does not load or is not a profile, skip it and say so in the report.

STEP 1 — FIND CANDIDATES IN PUBLIC NEWS FIRST (no login needed). With web search, look for dated executive-move
announcements for the family's roles in the last ~6 months:
- Trade press people-moves: AdExchanger, Adweek, Digiday, MediaPost, PocketGamer.biz, mobilegamer.biz ("joins as",
  "appointed", "hires", "names" + the family's title words).
- Company press releases and newsrooms (PR Newswire, Business Wire, company blogs).
- Conference speaker bios (Cannes Lions, Advertising Week, Programmatic I/O, GDC, Web Summit) for current holders of
  the family's roles.
Keep a list of (company, title, source URL). These identify people; their full career text still comes from LinkedIn
(STEP 3).

STEP 2 — BROWSER. Use the built-in browser of the Claude desktop app; if unavailable, Claude in Chrome. It must
already be signed in to LinkedIn. READ-ONLY: never click Connect, Message, Follow, Like, or any button that changes
anything; never sign in or enter credentials. If LinkedIn shows a security check, CAPTCHA or sign-in page, stop using
LinkedIn, keep what you have, and say so. Space page loads several seconds apart. Experience pages may render empty at
first: wait about 9 seconds and scroll before reading text.
For each family: up to (target − have) people, at most 30, who CURRENTLY hold a Director-level-or-above role whose
title matches the family's title_keywords (for "Partnerships": partnerships, alliances or business development
leaders, preferring people who started the role in the last ~12 months; for "GM / Regional lead": general managers
and regional or country business leads). Start with the people found in STEP 1, then LinkedIn people search with the
family's title words. Prefer the US and the SF Bay Area; include APAC (Singapore, Seoul, Tokyo) only if the US gives
too few. Judge seniority from the role's described scope, not the title word alone. Prefer these companies first:
OpenAI, Anthropic, Perplexity, Google, Apple, Meta, Amazon Ads, Reddit, Roblox, Duolingo, Moloco, AppLovin,
Mintegral, TikTok, Snap, Pinterest, Unity, Liftoff, Digital Turbine, Samsung Ads; then other ad tech, AI and platform
companies. Do not pick the same person for two families.
(The geography and the company list above are the previous owner's targets. Change them for another user.)

STEP 3 — READ EACH PROFILE. Open https://www.linkedin.com/in/<slug>/details/experience/ and copy the full experience
section text as displayed (titles, companies, date lines, locations, descriptions). Open /details/education/ and copy
EVERY education entry as one line per degree with degree, field, school and years (school names are required: the
app reads school tier and degree field). If LinkedIn is unavailable for a person found in STEP 1, use the press
release or speaker bio text instead, but only if it states past roles with years; set "source_type": "press" for
those (the app skips entries without dated roles).

STEP 4 — WRITE ONE FILE PER FAMILY (privacy rules are strict). No person's name, profile URL, photo, email or other
identifier — only company, title and the copied text; remove the person's name if it appears inside the copied text.
Write into <APP>/inbox/hires_<family-slug>_<YYYY-MM-DD>.json (write a .tmp name first, validate with python3 -m
json.tool, then rename to .json) in exactly this shape:
{"kind": "holders", "cluster": "<family exactly as in requests.json>", "as_of": "<YYYY-MM>", "source": "<who: e.g. US
Director+ Ad Sales role holders>; LinkedIn experience and education text plus public announcements, read
<YYYY-MM-DD>", "holders": [{"company": "<current employer>", "title": "<current title>", "source_type": "linkedin" or
"press", "experience_text": "Experience\n<copied text>", "education_text": "<degree lines separated by newlines>"}]}
The app reads these files within a minute, derives factor values only, deletes the files, and files proposals that
the owner approves or rejects. Do not edit requests.json, profile_requests.json or anything else in the folder except
research_lock.txt.

STEP 5 — REPORT. At most 8 short lines: profile links read (count, any skipped); per family, number of holders
written (LinkedIn vs press) and how many at watchlist companies; families not finished and why; sources and searches
that worked or failed; any security check; file names. Facts only, no probabilities, no advice. Do not write to
memory, Google Drive, Docs or any dashboard.
