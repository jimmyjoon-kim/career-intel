"""Workable public job board API. List: POST https://apply.workable.com/api/v3/accounts/{account}/jobs with a query and a
paging token; full text: GET /api/v2/accounts/{account}/jobs/{shortcode}."""

from __future__ import annotations

import httpx

from . import sources_common as sc

API = "https://apply.workable.com/api"


def _location(loc: dict) -> str:
    return ", ".join(p for p in (loc.get("city"), loc.get("region"), loc.get("country")) if p)


def _description(detail: dict) -> str:
    return "\n".join(sc.text_of(detail.get(k, "")) for k in ("description", "requirements", "benefits") if detail.get(k))


def fetch(client: httpx.Client, slug: str, terms=sc.DIRECTOR_TERMS, screen: sc.Screen | None = None) -> sc.JobList:
    out, seen = sc.JobList(), set()
    for term in terms:
        token = ""
        for page in range(sc.PAGE_CAP):
            data = sc.post_json(client, f"{API}/v3/accounts/{slug}/jobs",
                                {"query": term, "location": [], "department": [], "worktype": [], "remote": [], "token": token})
            for j in data.get("results") or []:
                code = j.get("shortcode") or ""
                if not code or code in seen:
                    continue
                seen.add(code)
                location = _location(j.get("location") or {})
                title = j.get("title", "")
                desc = ""
                if screen is None or screen(title, location):
                    sc.pause()
                    desc = _description(sc.get_json(client, f"{API}/v2/accounts/{slug}/jobs/{code}"))
                out.append({"title": title, "url": f"https://apply.workable.com/{slug}/j/{code}/", "location": location,
                            "description": desc, "remote": sc.remote_of(location, j.get("remote")),
                            "pay": sc.pay_of(desc), "posted": (j.get("published") or "")[:10]})
            token = data.get("nextPage") or ""
            if not token:
                break
            sc.pause()
        else:
            out.truncated = True
        sc.pause()
    return out
