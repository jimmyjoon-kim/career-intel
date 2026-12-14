"""Job sourcing agent. Reads employer job boards directly (Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Workday and
Recruitee public APIs; no model calls), keeps the titles that match at least one user's own targets (roles, level,
locations, country-scope answer), fingerprints each posting and marks vanished ones closed.
A weekly web search (Claude, capped) covers employers that use other systems."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Board, Posting
from . import sources_common as sc
from . import sources_recruitee, sources_smartrecruiters, sources_workable, sources_workday
from .sources_common import PAY, JobList, text_of  # noqa: F401  (text_of / PAY stay importable from here)

log = logging.getLogger(__name__)
SEED_BOARDS = Path(__file__).resolve().parents[2] / "seed" / "ats_boards.json"

LEVEL = re.compile(r"\b(director|head of|head,|vp|vice president|chief|general manager|svp|evp|gm)\b|"
                   r"\b(regional|country|area|apac|emea|latam|global|international)\b[^,]{0,25}\bmanager\b|"
                   r"\bmanager\b[^,]{0,40}\b(apac|emea|latam|regional|global|international)\b|"
                   r"\b(business development|partnerships?|alliances?)\b[^,]{0,20}\blead\b", re.I)
FUNC = re.compile(r"partner|alliance|business development|\bbd\b|sales|revenue|growth|monetiz|advertis|commercial|"
                  r"\bads?\b|go[- ]to[- ]market|\bgtm\b|strategy|publisher|developer relations|"
                  r"country manager|general manager|managing director|\bgm\b", re.I)
# Commercial scope only: finance, accounting, legal, engineering, people and similar functions are out even with "revenue"
# or "strategy" in the title.
NON_COMMERCIAL = re.compile(r"accounting|accountant|controller|\bfinance\b|financial planning|\bfp&a\b|\btax\b|audit|treasury|"
                            r"legal|counsel|compliance|privacy|security engineer|engineering|\bengineer\b|software|data scien|"
                            r"recruit|talent acquisition|people (?:ops|operations|partner)|\bhr\b|human resources|"
                            r"procurement|facilities|design(?:er)?\b|research scientist", re.I)
EXCLUDE = re.compile(r"country manager|\b(korea|japan|china|germany|france|italy|spain|uk|united kingdom|india|brazil|"
                     r"mexico|canada|australia|singapore|dach|nordics|benelux)\b", re.I)
US = re.compile(r"united states|\bu\.?s\.?a?\b|\bremote\b(?![^,]*(uk|europe|emea|canada|india|apac))|san francisco|bay area|"
                r"palo alto|mountain view|menlo park|san mateo|redwood city|sunnyvale|san jose|oakland|foster city|"
                r"new york|seattle|los angeles|austin|boston|chicago|denver|atlanta|miami|washington|"
                r",\s*(ca|ny|wa|tx|ma|il|co|ga|fl|dc|or|nc|va|nj|ut)\b", re.I)
NON_US = re.compile(r"london|dublin|paris|berlin|munich|amsterdam|toronto|vancouver|tokyo|seoul|singapore|sydney|"
                    r"bangalore|bengaluru|tel aviv|sao paulo|mexico city|\buk\b|united kingdom|ireland|germany|france|"
                    r"canada|japan|korea|india|australia|israel|brazil|emea|apac|latam", re.I)
BAY = re.compile(r"san francisco|bay area|palo alto|mountain view|menlo park|san mateo|redwood city|sunnyvale|"
                 r"san jose|oakland|foster city|south san francisco|burlingame|santa clara|cupertino", re.I)
URL_SLUG = [("greenhouse", re.compile(r"(?:job-boards|boards)\.greenhouse\.io/([A-Za-z0-9_-]+)")),
            ("lever", re.compile(r"jobs\.lever\.co/([A-Za-z0-9_.-]+)")),
            ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)")),
            ("smartrecruiters", re.compile(r"jobs\.smartrecruiters\.com/([A-Za-z0-9_.%-]+)/")),
            ("workable", re.compile(r"apply\.workable\.com/([A-Za-z0-9_.%-]+)/j/")),
            ("recruitee", re.compile(r"https?://([a-z0-9-]+)\.recruitee\.com/o/"))]
# Board types read by fetch_board. Workday boards use the slug "tenant|wdN|site" (see sources_workday).
SUPPORTED_ATS = ("greenhouse", "lever", "ashby", "smartrecruiters", "workable", "workday", "recruitee")


def fingerprint(title: str, description: str) -> str:
    return hashlib.sha256(f"{title.strip()}\n{re.sub(r'\s+', ' ', description).strip()}".encode()).hexdigest()


US_NAMES = {"sf bay area", "bay area", "remote", "remote us", "united states", "us", "usa"}


def profile_locations(db: Session) -> list[str]:
    """Locations on any profile beyond the US default (e.g. "Seoul, South Korea", "Singapore")."""
    from ..models import Profile

    out: list[str] = []
    for locs in db.scalars(select(Profile.locations)):
        for loc in locs or []:
            name = (loc or "").strip()
            if name and name.lower() not in US_NAMES and not US.search(name) and name not in out:
                out.append(name)
    return out


def _loc_pattern(names: list[str]) -> re.Pattern | None:
    cities = [re.escape(n.split(",")[0].strip()) for n in names if len(n.split(",")[0].strip()) >= 4]
    return re.compile("|".join(cities), re.I) if cities else None


def custom_roles(db: Session) -> list[tuple[str, list[str]]]:
    """Roles users added that are not built-in families: (name, title words that must all appear)."""
    from ..models import PoolRequest
    from ..v2 import families

    built_in = {f["key"].lower() for f in families.FAMILIES}
    out = []
    for r in db.scalars(select(PoolRequest)):
        if r.family.lower() in built_in or getattr(r, "approved", True) is False:
            continue  # a role awaiting the admin's approval gets no collection of any kind
        words = families._custom_pattern(r.family).replace("\\", "").split("|")
        out.append((r.family, [w for w in words if w]))
    return out


def keep(title: str, location: str, extra: re.Pattern | None = None,
         roles: list[tuple[str, list[str]]] | None = None) -> tuple[bool, str]:
    """Collection screen (broad on purpose; the level assessor and your preferences decide later).
    Keeps commercial titles that read as Director+ or as a regional/global leadership role whatever the title word,
    and Director+ titles of any role a user added (every word of the role's name in the title)."""
    t = (title or "").lower()
    custom = bool(LEVEL.search(title) and any(ws and all(w in t for w in ws) for _, ws in (roles or [])))
    if not custom and not (LEVEL.search(title) and FUNC.search(title)):
        return False, "not a senior commercial title"
    # Country-scoped and Country Manager titles are kept: whether they fit is a preference, judged at scoring time.
    if NON_COMMERCIAL.search(title) and not custom:
        return False, "not a commercial role"
    loc = location or ""
    if extra is not None and extra.search(loc):
        return True, ""
    if NON_US.search(loc) and not US.search(loc):
        return False, "outside your locations"
    return True, ""


# ---- Per-user discovery: what is kept follows each user's own answers --------------------------------------------------

REGIONS = {
    "apac": "singapore|japan|tokyo|korea|seoul|australia|sydney|india|china|hong kong|taiwan|indonesia|thailand|vietnam|philippines|new zealand",
    "asia": "singapore|japan|tokyo|korea|seoul|india|china|hong kong|taiwan|indonesia|thailand|vietnam|philippines",
    "emea": "london|dublin|paris|berlin|munich|amsterdam|madrid|milan|stockholm|zurich|tel aviv|dubai|united kingdom|ireland|germany|france|"
            "netherlands|spain|italy|sweden|switzerland|israel|uae",
    "europe": "london|dublin|paris|berlin|munich|amsterdam|madrid|milan|stockholm|zurich|united kingdom|ireland|germany|france|"
              "netherlands|spain|italy|sweden|switzerland",
    "latam": "sao paulo|mexico city|brazil|mexico|argentina|colombia|chile|buenos aires|bogota",
    "uk": "london|united kingdom|england|manchester|edinburgh",
}
GENERIC_ROLE_WORDS = {"of", "the", "and", "head", "director", "vp", "vice", "president", "senior", "sr", "manager", "lead",
                      "chief", "officer", "global", "regional", "group", "principal", "svp", "evp", "general", "for", "in",
                      "management", "mgmt"}
# Extra title words that reach below Director for a user whose minimum level is lower.
MANAGER_LEVEL = re.compile(r"\b(senior manager|sr\.? manager|manager|lead|principal|head)\b", re.I)


def region_pattern(names: list[str]) -> re.Pattern | None:
    """City / country words for each location a user named; a region name (APAC, EMEA, Europe...) expands to its countries."""
    bits: list[str] = []
    for n in names:
        key = (n or "").strip().lower()
        if key in REGIONS:
            bits += [re.escape(key), REGIONS[key]]
            continue
        city = (n or "").split(",")[0].strip()
        if len(city) >= 4:
            bits.append(re.escape(city))
    return re.compile("|".join(bits), re.I) if bits else None


def role_pattern(role: str) -> tuple[re.Pattern | None, bool]:
    """Title pattern for one target role the user typed, and whether it is one of the built-in commercial role families."""
    from ..v2 import families

    low = (role or "").strip().lower()
    if not low:
        return None, False
    for f in families.FAMILIES:
        if low in (f["key"].lower(), f["label"].lower()):
            return re.compile(f["title"], re.I), True
    words = [w for w in re.findall(r"[a-z][a-z&/+.-]+", low) if w not in GENERIC_ROLE_WORDS]
    if not words:
        return re.compile(re.escape(low), re.I), False
    # every core word must appear, each matched on its first six letters ("partnerships" also finds "partner")
    look = "".join(f"(?=.*\\b{re.escape(w[:6])})" for w in words)
    return re.compile(f"^{look}.*$", re.I | re.S), False


@dataclass
class Target:
    """What one user wants collected. A posting is kept when at least one Target accepts it."""

    user_id: int | None = None
    roles: list[str] = field(default_factory=list)
    role_pats: list[tuple[re.Pattern, bool]] = field(default_factory=list)  # (pattern, built-in commercial family)
    commercial: bool = True  # also accept the broad commercial title screen (FUNC, minus NON_COMMERCIAL)
    level: re.Pattern | None = LEVEL
    loc_extra: re.Pattern | None = None
    us_ok: bool = True
    drop_country_scope: bool = False
    excluded: re.Pattern | None = None
    min_level: str = "Director"

    def accepts(self, title: str, location: str) -> tuple[bool, str]:
        if self.excluded is not None and self.excluded.search(title or ""):
            return False, "excluded title term"
        if self.level is not None and not self.level.search(title or ""):
            return False, "below your level"
        hit = next(((p, built) for p, built in self.role_pats if p.search(title or "")), None)
        broad = self.commercial and FUNC.search(title or "") is not None
        if hit is None and not broad:
            return False, "not one of your roles"
        # the commercial screen drops finance / legal / engineering titles; a custom role the user typed is exempt
        if NON_COMMERCIAL.search(title or "") and not (hit and not hit[1]):
            return False, "not a commercial role"
        if self.drop_country_scope and EXCLUDE.search(title or ""):
            return False, "country-scoped role"
        loc = location or ""
        if self.loc_extra is not None and self.loc_extra.search(loc):
            return True, ""
        if not loc.strip():
            return True, ""  # unstated location is kept for the reader
        if self.us_ok:
            return (False, "outside your locations") if NON_US.search(loc) and not US.search(loc) else (True, "")
        return False, "outside your locations"


def default_target(extra: re.Pattern | None = None) -> Target:
    """The commercial Director+ screen used before per-user discovery; used when no profile exists."""
    return Target(commercial=True, loc_extra=extra)


def target_for(prof) -> Target:
    from ..taxonomy import LEVEL_RANK

    roles = [r for r in (prof.target_roles or []) if r and r.strip()]
    pats = [(p, built) for p, built in (role_pattern(r) for r in roles) if p is not None]
    commercial = not roles or any(built or FUNC.search(r) for (_, built), r in zip(pats, roles))
    rank = LEVEL_RANK.get(prof.min_level or "Director", LEVEL_RANK["Director"])
    level = LEVEL if rank >= LEVEL_RANK["Director"] else (None if rank == 0 else re.compile(LEVEL.pattern + "|" + MANAGER_LEVEL.pattern, re.I))
    names = [l for l in (prof.locations or []) if l and l.strip()]
    us_named = any(US.search(n) or n.strip().lower() in US_NAMES for n in names)
    work_auth = prof.work_auth or {}
    us_ok = (not names) or us_named or bool(prof.relocating) or work_auth.get("US") in ("authorized", "needs_sponsorship")
    terms = [t.strip() for t in (prof.excluded_title_terms or []) if t and t.strip()]
    non_us = [n for n in names if not (US.search(n) or n.strip().lower() in US_NAMES)]
    return Target(user_id=prof.user_id, roles=roles, role_pats=pats, commercial=commercial, level=level,
                  loc_extra=region_pattern(non_us), us_ok=us_ok, drop_country_scope=bool(prof.exclude_country_scope),
                  excluded=re.compile("|".join(re.escape(t) for t in terms), re.I) if terms else None,
                  min_level=prof.min_level or "Director")


def build_targets(db: Session) -> list[Target]:
    """One Target per user profile, plus one for role families added through pool requests. No profiles: the default screen."""
    from ..models import Profile

    out = [target_for(p) for p in db.scalars(select(Profile))]
    if not out:
        return [default_target(_loc_pattern(profile_locations(db)))]
    pool = custom_roles(db)
    if pool:
        words = [ws for _, ws in pool]
        extra = region_pattern(profile_locations(db))
        pats = [(re.compile("^" + "".join(f"(?=.*{re.escape(w)})" for w in ws) + ".*$", re.I | re.S), False) for ws in words if ws]
        out.append(Target(user_id=None, roles=[n for n, _ in pool], role_pats=pats, commercial=False, loc_extra=extra))
    return out


def keep_any(title: str, location: str, targets: list[Target]) -> tuple[bool, str]:
    reason = "no target"
    for t in targets:
        ok, why = t.accepts(title, location)
        if ok:
            return True, ""
        reason = why
    return False, reason


def search_terms(targets: list[Target]) -> tuple[str, ...]:
    """Title words sent to boards that search server-side. Manager is added when any user's minimum level is below Director."""
    from ..taxonomy import LEVEL_RANK

    terms = list(sc.DIRECTOR_TERMS)
    if any(LEVEL_RANK.get(t.min_level, 3) < LEVEL_RANK["Director"] for t in targets):
        terms += ["senior manager", "manager"]
    return tuple(terms)


def discovery_report(db: Session) -> dict:
    """Per user: how many open (and unverified) postings and how many companies match that user's targets.
    Counts use the stored title, location and company. Also the postings no user's targets match, and the concentration."""
    from ..models import Profile

    rows = [(p.company or "", p.title or "", p.location or "") for p in
            db.scalars(select(Posting).where(Posting.status.in_(("open", "unverified"))))]
    users, matched_any = [], set()
    for prof in db.scalars(select(Profile)):
        t = target_for(prof)
        hit = [i for i, (_, title, loc) in enumerate(rows) if t.accepts(title, loc)[0]]
        matched_any.update(hit)
        comp = Counter(rows[i][0] for i in hit)
        users.append({"user_id": prof.user_id, "roles": t.roles, "min_level": t.min_level, "postings": len(hit),
                      "companies": len(comp), "largest_company": comp.most_common(1)[0][0] if comp else "",
                      "largest_company_share": round(max(comp.values()) / len(hit), 3) if hit else 0.0})
    return {"users": users, "open_or_unverified": len(rows), "matched_by_no_user": len(rows) - len(matched_any),
            "concentration": concentration(db)}


def concentration(db: Session) -> dict:
    """Largest employer's share of open postings (the health check's measure)."""
    c = Counter(p.company for p in db.scalars(select(Posting).where(Posting.status == "open")))
    n = sum(c.values())
    top = c.most_common(1)[0] if c else ("", 0)
    return {"open": n, "companies": len(c), "largest": top[0], "largest_count": top[1], "share": round(top[1] / n, 3) if n else 0.0}


# ---- Reading boards -----------------------------------------------------------------------------------------------------

def board_marker(ats: str, slug: str) -> str:
    """Text every posting URL of this board contains (used to close postings that vanished from it)."""
    return sources_workday.url_marker(slug) if ats == "workday" else slug


def fetch_board(client: httpx.Client, ats: str, slug: str, screen: sc.Screen | None = None,
                terms: tuple[str, ...] | None = None) -> JobList:
    """Returns [{title, url, location, description, remote, pay, posted}]. Raises on HTTP errors.
    screen(title, location) lets boards that need a second request per posting (SmartRecruiters, Workable, Workday) skip
    the text of titles nobody wants; terms are title words for boards that search server-side."""
    out = JobList()
    if ats == "greenhouse":
        r = client.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", params={"content": "true"})
        r.raise_for_status()
        for j in r.json().get("jobs", []):
            desc = text_of(j.get("content", ""))
            loc = (j.get("location") or {}).get("name", "")
            out.append({"title": j.get("title", ""), "url": j.get("absolute_url", ""), "location": loc, "description": desc,
                        "remote": "yes" if re.search(r"remote", loc, re.I) else "unstated",
                        "pay": (PAY.search(desc) or [""])[0], "posted": (j.get("updated_at") or "")[:10]})
    elif ats == "lever":
        r = client.get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"})
        r.raise_for_status()
        for j in r.json():
            parts = [j.get("descriptionPlain", "")] + [f'{x.get("text", "")}\n{text_of(x.get("content", ""))}' for x in j.get("lists", [])]
            desc = "\n".join(p for p in parts + [j.get("additionalPlain", "")] if p)
            cat = j.get("categories") or {}
            sal = j.get("salaryRange") or {}
            pay = f'${sal["min"]:,}–${sal["max"]:,}' if sal.get("min") and sal.get("max") else (PAY.search(desc) or [""])[0]
            out.append({"title": j.get("text", ""), "url": j.get("hostedUrl", ""), "location": cat.get("location", ""),
                        "description": desc, "remote": "yes" if j.get("workplaceType") == "remote" else
                        "hybrid" if j.get("workplaceType") == "hybrid" else "unstated", "pay": pay,
                        "posted": datetime.fromtimestamp(j["createdAt"] / 1000, timezone.utc).date().isoformat() if j.get("createdAt") else ""})
    elif ats == "ashby":
        r = client.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", params={"includeCompensation": "true"})
        r.raise_for_status()
        for j in r.json().get("jobs", []):
            desc = j.get("descriptionPlain") or text_of(j.get("descriptionHtml", ""))
            comp = (j.get("compensation") or {}).get("compensationTierSummary") or (PAY.search(desc) or [""])[0]
            out.append({"title": j.get("title", ""), "url": j.get("jobUrl", ""), "location": j.get("location", ""),
                        "description": desc, "remote": "yes" if j.get("isRemote") else "unstated", "pay": comp,
                        "posted": (j.get("publishedAt") or "")[:10]})
    elif ats in ("smartrecruiters", "workable", "workday", "recruitee"):
        mod = {"smartrecruiters": sources_smartrecruiters, "workable": sources_workable, "workday": sources_workday,
               "recruitee": sources_recruitee}[ats]
        got = mod.fetch(client, slug, terms or sc.DIRECTOR_TERMS, screen)
        out.truncated = got.truncated
        out.extend(got)
    else:
        raise ValueError(f"unknown board type {ats}")
    kept = JobList(j for j in out if j["title"] and j["url"])
    kept.truncated = out.truncated
    return kept


def seed_boards(db: Session) -> int:
    """Adds boards that are in the seed file (or seen in posting URLs) and not yet in the table.
    A board is identified by ats + slug (case-insensitive). Every existing row counts, including boards switched off
    (active false) or removed (removed true), so the owner's choices are never undone and nothing is added twice."""
    have = {(b.ats, b.slug.lower()) for b in db.scalars(select(Board))}
    found: dict[tuple[str, str], tuple[str, bool]] = {}
    if SEED_BOARDS.exists():
        for b in json.loads(SEED_BOARDS.read_text()):
            if b.get("ats") in SUPPORTED_ATS and b.get("slug"):
                found.setdefault((b["ats"], b["slug"].lower()), (b.get("company", "") or "", b["slug"], bool(b.get("verified"))))
    for url, company in db.execute(select(Posting.url, Posting.company)):
        for ats, pat in URL_SLUG:
            m = pat.search(url or "")
            if m:
                found.setdefault((ats, m.group(1).lower()), (company or "", m.group(1), False))
    added = 0
    for (ats, low), (company, slug, verified) in found.items():
        if (ats, low) not in have:
            db.add(Board(ats=ats, slug=slug, company=company or slug, verified=verified))
            have.add((ats, low))
            added += 1
    db.commit()
    return added


JOB_ID = re.compile(r"(?:gh_jid=|/jobs?/|/postings?/|/o/)([0-9]{6,}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", re.I)
# Other board URL shapes: Lever / Ashby (uuid after the slug), SmartRecruiters (numeric id after the slug), Workable (/j/code),
# Workday (requisition number at the end of the path).
JOB_ID_OTHER = [re.compile(r"[/=]([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:[/?#]|$)", re.I),
                re.compile(r"smartrecruiters\.com/[^/]+/(\d{6,})", re.I),
                re.compile(r"/j/([0-9a-f]{8,12})(?:[/?#]|$)", re.I),
                re.compile(r"_((?:jr|r|req|reqid)-?\d{4,})(?:-\d+)?(?:[/?#]|$)", re.I)]
UNVERIFIED_DAYS = 30


def job_id(url: str) -> str | None:
    m = JOB_ID.search(url or "")
    if m:
        return m.group(1).lower()
    for pat in JOB_ID_OTHER:
        m = pat.search(url or "")
        if m:
            return m.group(1).lower()
    return None


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _same_company(a: str, b: str) -> bool:
    a, b = _norm(a), _norm(b)
    return bool(a and b and (a == b or a.startswith(b + " ") or b.startswith(a + " ")))


def expire_unverified(db: Session, today: str) -> int:
    """A posting found by web search and never confirmed on a live board is marked stale after 30 days."""
    from datetime import date as _d

    n = 0
    for p in db.scalars(select(Posting).where(Posting.status == "unverified")):
        try:
            age = (_d.fromisoformat(today) - _d.fromisoformat((p.first_seen or today)[:10])).days
        except ValueError:
            continue
        if age > UNVERIFIED_DAYS:
            p.status, p.verification = "stale", f"found by web search {p.first_seen}; not confirmed on a live board in {UNVERIFIED_DAYS} days"
            n += 1
    db.commit()
    return n


def find_duplicate(db: Session, company: str, src: str, j: dict, fp: str) -> tuple[Posting | None, str]:
    """The same job already stored under another URL. Returns (posting, kind) with kind 'web' (an unverified web find that
    this board listing now confirms) or 'board' (already stored from another board; keep that one, store nothing new).
    Matching: the board's job id; or same company + same title + same location; for two boards also same text."""
    jid = job_id(j["url"])
    title, loc = _norm(j["title"]), _norm(j["location"])
    # 1. web finds (no description): by job id, then by company + title (+ location when both state one)
    for w in db.scalars(select(Posting).where(Posting.status == "unverified")):
        if jid and job_id(w.url) == jid:
            return w, "web"
        if _same_company(w.company, company) and _norm(w.title) == title and (not loc or not w.location or _norm(w.location) == loc):
            return w, "web"
    # 2. open postings read from another board
    for w in db.scalars(select(Posting).where(Posting.status == "open", Posting.source != src, Posting.company == company)):
        if jid and job_id(w.url) == jid:
            return w, "board"
        if w.content_hash == fp and _norm(w.location) == loc:
            return w, "board"
    return None, ""


def upsert(db: Session, company: str, src: str, j: dict, today: str) -> str:
    """'new' | 'changed' | 'same' | 'duplicate'. A changed fingerprint clears the reader's check so it is read again.
    One job is stored once: a web find that a board now lists becomes that board's posting; a job listed on two boards
    stays with the board that stored it first (counted as 'duplicate')."""
    fp = fingerprint(j["title"], j["description"])
    p = db.scalar(select(Posting).where(Posting.url == j["url"]))
    base = dict(company=company, title=j["title"][:300], location=j["location"][:300], remote_flag=j["remote"],
                bay_area=bool(BAY.search(j["location"] or "")), pay_range=(j["pay"] or "")[:300],
                description=j["description"], posted=j["posted"] or "unknown", status="open", last_seen=today,
                source=src, verification=f"listed on {src} board, checked {today}")
    if p is None:
        db.flush()  # the session does not autoflush: postings added earlier in this run must be visible to the duplicate check
        dup, kind = find_duplicate(db, company, src, j, fp)
        if dup is not None and kind == "board":
            dup.last_seen = today
            return "duplicate"
        if dup is not None:
            p = dup
            p.url = j["url"][:1000]
    if p is None:
        db.add(Posting(url=j["url"][:1000], first_seen=today, content_hash=fp, read_check={}, **base))
        return "new"
    changed = p.content_hash != fp
    for k, v in base.items():
        setattr(p, k, v)
    if changed:
        p.content_hash, p.read_check = fp, {}
    return "changed" if changed else "same"


def http_result(err: Exception) -> str:
    if isinstance(err, httpx.HTTPStatusError):
        return f"HTTP {err.response.status_code}"
    return type(err).__name__


def read_board(db: Session, client: httpx.Client, b: Board, targets: list[Target], terms: tuple[str, ...], today: str,
               tally: dict, ingest: bool = True) -> dict:
    """Reads one board once. Stores the postings that match a user's targets (ingest) and closes vanished ones.
    Never raises: a failing board is recorded on the board row and in tally["boards_failed"].
    Returns {ok, http, listed, kept, truncated}."""
    screen = lambda title, loc: keep_any(title, loc, targets)[0]  # noqa: E731
    try:
        jobs = fetch_board(client, b.ats, b.slug, screen, terms)
    except Exception as err:  # noqa: BLE001 — one bad board must not stop the others
        b.last_status, b.last_checked = f"failed: {str(err)[:150]}", datetime.now(timezone.utc)
        tally["boards_failed"].append(f"{b.ats}/{b.slug}")
        db.commit()
        return {"ok": False, "http": http_result(err), "listed": 0, "kept": 0, "truncated": False}
    b.last_checked = datetime.now(timezone.utc)
    matched = [j for j in jobs if keep_any(j["title"], j["location"], targets)[0]]
    if not ingest:
        b.last_status = f"ok: {len(matched)} kept of {len(jobs)}"
        tally["boards_ok"] += 1
        db.commit()
        return {"ok": True, "http": "HTTP 200", "listed": len(jobs), "kept": len(matched), "truncated": jobs.truncated}
    tally["screened_out"] += len(jobs) - len(matched)
    seen = set()
    for j in matched:
        seen.add(j["url"])
        tally[upsert(db, b.company, b.ats, j, today)] += 1
    # Postings from this board that are no longer listed are closed, unless the read stopped at its page cap.
    # (same board and same company: a short slug must not close another company's postings)
    if jobs.truncated:
        tally["truncated"].append(f"{b.ats}/{b.slug}")
    else:
        for p in db.scalars(select(Posting).where(Posting.source == b.ats, Posting.status == "open", Posting.company == b.company,
                                                  Posting.url.like(f"%{board_marker(b.ats, b.slug)}%"))):
            if p.url not in seen:
                p.status, p.verification = "closed", f"no longer on {b.ats} board, checked {today}"
                tally["closed"] += 1
    b.last_status = f"ok: {len(seen)} kept of {len(jobs)}" + (" (page cap reached)" if jobs.truncated else "")
    tally["boards_ok"] += 1
    db.commit()
    return {"ok": True, "http": "HTTP 200", "listed": len(jobs), "kept": len(seen), "truncated": jobs.truncated}


def new_tally() -> dict:
    return {"boards_ok": 0, "boards_failed": [], "new": 0, "changed": 0, "same": 0, "duplicate": 0, "screened_out": 0,
            "closed": 0, "truncated": []}


def run_boards(db: Session, client: httpx.Client | None = None) -> dict:
    seed_boards(db)
    targets = build_targets(db)
    today = date.today().isoformat()
    own = client is None
    client = client or httpx.Client(timeout=sc.REQUEST_TIMEOUT, headers={"User-Agent": "career-intel/1.0"})
    terms = search_terms(targets)
    tally = new_tally()
    try:
        for b in db.scalars(select(Board).where(Board.active.is_(True), Board.removed.is_(False))):
            read_board(db, client, b, targets, terms, today, tally)
            sc.pause()
    finally:
        if own:
            client.close()
    tally["unverified_expired"] = expire_unverified(db, today)
    return tally


WEB_QUERIES = ["Director or VP of Partnerships, US or US-remote, ad tech or mobile app monetization",
               "Head of Business Development or Strategic Partnerships at AI companies, San Francisco Bay Area or US-remote",
               "Director or VP of Ad Sales or Revenue, US, ad tech, retail media or gaming"]


def location_queries(names: list[str]) -> list[str]:
    return [f"Director, Head of or VP of Partnerships, Business Development or Ad Sales with regional (APAC or global) scope, "
            f"based in {n}; not Country Manager and not single-country roles" for n in names]


def company_queries(db: Session, limit: int = 10) -> list[str]:
    """Companies users asked to watch (set-up), with each user's first target role."""
    from ..models import Profile

    out = []
    for p in db.scalars(select(Profile)):
        role = (p.target_roles or ["Director-level"])[0]
        for c in (p.target_companies or [])[:5]:
            q = f"{role} roles at {c}, open now"
            if q not in out:
                out.append(q)
    return out[:limit]


def role_queries(roles: list[tuple[str, list[str]]]) -> list[str]:
    return [f"{name} (Director, Head of or VP level), US or US-remote, tech, ad tech or AI companies" for name, _ in roles]


def run_web(db: Session, run_id: int | None, profile_summary: str, only_locations: bool = False,
            only_roles: bool = False) -> dict:
    """Web search for employers whose boards are not readable directly, and for profile locations outside the US.
    Results are kept as 'unverified'."""
    from ..matches import web_search

    names = profile_locations(db)
    targets = build_targets(db)
    roles = custom_roles(db)
    if only_roles:  # a user just added a role: search for that kind of posting now
        queries = role_queries(roles[-3:])
    else:
        queries = location_queries(names) + ([] if only_locations else WEB_QUERIES + role_queries(roles)
                                             + company_queries(db))
    today, added, notes = date.today().isoformat(), 0, []
    stored = list(db.execute(select(Posting.url, Posting.company, Posting.title, Posting.location)
                             .where(Posting.status.in_(("open", "unverified")))))
    for q in queries:
        res = web_search(q, profile_summary, max_results=8, agent="sourcing", run_id=run_id, max_uses=3)
        if res.get("note", "").startswith("Search failed"):
            notes.append(res["note"])
            if "Monthly cap" in res["note"]:
                break
            continue
        for r in res.get("results", []):
            if not (r.get("url") and r.get("seen_in_search")):
                continue  # only URLs that appeared in actual search results
            ok, _ = keep_any(r.get("title", ""), r.get("location", ""), targets)
            if not ok or db.scalar(select(Posting.id).where(Posting.url == r["url"])):
                continue
            # the same job already stored from a board or an earlier search, under another URL
            jid, rc, rt, rl = job_id(r["url"]), r.get("company", ""), _norm(r.get("title", "")), _norm(r.get("location", ""))
            if any((jid and job_id(u) == jid) or (_same_company(c, rc) and _norm(t) == rt and (not rl or not l or _norm(l) == rl))
                   for u, c, t, l in stored):
                continue
            from ..extract import _guess_cluster
            from ..taxonomy import infer_level

            title = r.get("title", "")[:300]
            db.add(Posting(company=r.get("company", "")[:200], title=title, url=r["url"][:1000],
                           location=r.get("location", "")[:300], bay_area=bool(BAY.search(r.get("location", ""))),
                           level_band=infer_level(title), role_cluster=_guess_cluster(title),
                           status="unverified", source="web", first_seen=today, last_seen=today,
                           verification=f"found by web search {today}; not checked on the live board", read_check={}))
            stored.append((r["url"], r.get("company", ""), title, r.get("location", "")))
            added += 1
    db.commit()
    boards = seed_boards(db)  # web finds on Greenhouse / Lever / Ashby: their boards are read (and verified) daily from now on
    return {"added_unverified": added, "queries": len(queries), "locations": names, "new_boards": boards, "notes": notes}


def fetch_description(url: str, client: httpx.Client | None = None) -> str:
    """Best effort: the visible text of a posting page (for tagging only; it does not prove the posting is open)."""
    own = client is None
    client = client or httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 career-intel"})
    try:
        r = client.get(url)
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            return ""
        html_ = re.sub(r"(?is)<(script|style|nav|header|footer|noscript)[^>]*>.*?</\1>", " ", r.text)
        text = text_of(html_)
        return text if len(text) > 600 else ""
    except Exception:  # noqa: BLE001
        return ""
    finally:
        if own:
            client.close()
