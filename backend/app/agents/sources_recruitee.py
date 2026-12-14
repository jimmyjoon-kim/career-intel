"""Recruitee public careers API: GET https://{company}.recruitee.com/api/offers/ returns every published offer with its
full text in one call."""

from __future__ import annotations

import httpx

from . import sources_common as sc


def fetch(client: httpx.Client, slug: str, terms=None, screen: sc.Screen | None = None) -> sc.JobList:
    data = sc.get_json(client, f"https://{slug}.recruitee.com/api/offers/")
    out = sc.JobList()
    for j in data.get("offers") or []:
        if j.get("status") not in (None, "published"):
            continue
        desc = "\n".join(sc.text_of(j.get(k, "")) for k in ("description", "requirements") if j.get(k))
        location = j.get("location") or ", ".join(p for p in (j.get("city"), j.get("country")) if p)
        out.append({"title": j.get("title", ""), "url": j.get("careers_url") or f"https://{slug}.recruitee.com/o/{j.get('slug', '')}",
                    "location": location, "description": desc, "remote": sc.remote_of(location, j.get("remote")),
                    "pay": sc.pay_of(desc), "posted": (j.get("published_at") or j.get("created_at") or "")[:10]})
    return out
