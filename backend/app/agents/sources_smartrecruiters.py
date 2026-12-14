"""SmartRecruiters public posting API: https://api.smartrecruiters.com/v1/companies/{company}/postings (list, with q= search)
and /postings/{id} (full text). List rows carry name, releasedDate and location; the text needs the second call."""

from __future__ import annotations

import httpx

from . import sources_common as sc

API = "https://api.smartrecruiters.com/v1/companies"
PAGE = 100


def _location(loc: dict) -> str:
    if loc.get("fullLocation"):
        return loc["fullLocation"]
    parts = [loc.get("city"), loc.get("region"), (loc.get("country") or "").upper()]
    return ", ".join(p for p in parts if p) + (" (remote)" if loc.get("remote") else "")


def _description(detail: dict) -> str:
    secs = ((detail.get("jobAd") or {}).get("sections")) or {}
    order = ("companyDescription", "jobDescription", "qualifications", "additionalInformation")
    return "\n".join(sc.text_of((secs.get(k) or {}).get("text", "")) for k in order if secs.get(k))


def fetch(client: httpx.Client, slug: str, terms=sc.DIRECTOR_TERMS, screen: sc.Screen | None = None) -> sc.JobList:
    out, seen = sc.JobList(), set()
    for term in terms:
        offset = 0
        for page in range(sc.PAGE_CAP):
            data = sc.get_json(client, f"{API}/{slug}/postings", {"q": term, "limit": PAGE, "offset": offset})
            rows = data.get("content") or []
            for j in rows:
                pid = str(j.get("id") or "")
                if not pid or pid in seen:
                    continue
                seen.add(pid)
                loc = j.get("location") or {}
                location = _location(loc)
                title = j.get("name", "")
                desc = ""
                if screen is None or screen(title, location):
                    sc.pause()
                    desc = _description(sc.get_json(client, f"{API}/{slug}/postings/{pid}"))
                out.append({"title": title, "url": f"https://jobs.smartrecruiters.com/{slug}/{pid}", "location": location,
                            "description": desc, "remote": sc.remote_of(location, loc.get("remote")),
                            "pay": sc.pay_of(desc), "posted": (j.get("releasedDate") or "")[:10]})
            offset += PAGE
            if len(rows) < PAGE or offset >= int(data.get("totalFound") or 0):
                break
            sc.pause()
        else:
            out.truncated = True
        sc.pause()
    return out
