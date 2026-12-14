"""Workday candidate-experience JSON ("cxs") endpoint, one tenant and site per board.

Board slug = "tenant|wdN|site", for example "nvidia|wd5|NVIDIAExternalCareerSite" (the pieces of
https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite). List: POST /wday/cxs/{tenant}/{site}/jobs with
searchText, limit (20 at most) and offset. Full text: GET /wday/cxs/{tenant}/{site}{externalPath}."""

from __future__ import annotations

import re

import httpx

from . import sources_common as sc

LIMIT = 20


def parse_slug(slug: str) -> tuple[str, str, str]:
    parts = slug.split("|")
    if len(parts) != 3 or not all(parts):
        raise ValueError(f"workday slug must be tenant|wdN|site, got {slug!r}")
    return parts[0], parts[1], parts[2]


def url_marker(slug: str) -> str:
    tenant, wd, _ = parse_slug(slug)
    return f"{tenant}.{wd}.myworkdayjobs.com"


def _posted(raw: str) -> str:
    """Workday gives "Posted Today", "Posted 3 Days Ago", "Posted 30+ Days Ago": stored as unknown unless a date is given."""
    m = re.search(r"\d{4}-\d{2}-\d{2}", raw or "")
    return m.group(0) if m else ""


def fetch(client: httpx.Client, slug: str, terms=sc.DIRECTOR_TERMS, screen: sc.Screen | None = None) -> sc.JobList:
    tenant, wd, site = parse_slug(slug)
    base = f"https://{tenant}.{wd}.myworkdayjobs.com"
    api = f"{base}/wday/cxs/{tenant}/{site}"
    out, seen = sc.JobList(), set()
    for term in terms:
        offset, total = 0, None
        for page in range(sc.PAGE_CAP):
            data = sc.post_json(client, f"{api}/jobs", {"appliedFacets": {}, "limit": LIMIT, "offset": offset, "searchText": term})
            rows = data.get("jobPostings") or []
            if total is None:
                total = int(data.get("total") or 0)
            for j in rows:
                path = j.get("externalPath") or ""
                if not path or path in seen:
                    continue
                seen.add(path)
                title, location = j.get("title", ""), j.get("locationsText", "")
                desc, posted, loc_full = "", _posted(j.get("postedOn", "")), location
                if screen is None or screen(title, location):
                    sc.pause()
                    info = sc.get_json(client, f"{api}{path}").get("jobPostingInfo") or {}
                    desc = sc.text_of(info.get("jobDescription", ""))
                    posted = info.get("startDate") or posted
                    loc_full = info.get("location") or location
                out.append({"title": title, "url": f"{base}/{site}{path}", "location": loc_full, "description": desc,
                            "remote": sc.remote_of(loc_full, (j.get("remoteType") or "").lower().startswith("remote")),
                            "pay": sc.pay_of(desc), "posted": (posted or "")[:10]})
            offset += LIMIT
            if len(rows) < LIMIT or offset >= (total or 0):
                break
            sc.pause()
        else:
            out.truncated = True
        sc.pause()
    return out
