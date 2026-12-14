"""Shared helpers for employer job-board readers (public JSON endpoints only; no sign-in, no scraping of aggregators)."""

from __future__ import annotations

import html
import re
import time
from collections.abc import Callable

import httpx

REQUEST_TIMEOUT = 25  # seconds per request
SPACING = 0.4  # seconds between requests to one host (tests set this to 0)
PAGE_CAP = 8  # pages per search term; a board that needs more is marked truncated
# Title words sent to boards that support a search term, so only relevant postings are pulled.
DIRECTOR_TERMS = ("director", "vice president", "head of", "general manager")
PAY = re.compile(r"\$\s?\d[\d,]{2,}(?:\.\d+)?\s?(?:k|K)?\s?(?:[-–—]|to)\s?\$?\s?\d[\d,]{2,}(?:\.\d+)?\s?(?:k|K)?")

# screen(title, location) -> True when the posting is worth a second request for its full text.
Screen = Callable[[str, str], bool]


class JobList(list):
    """List of posting dicts. truncated=True when a page cap stopped the read: absent postings must not be closed."""

    truncated: bool = False


def text_of(raw: str) -> str:
    t = html.unescape(raw or "")
    t = re.sub(r"<(br|/p|/li|/h\d)\s*/?>", "\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", t)).strip()


def pause() -> None:
    if SPACING > 0:
        time.sleep(SPACING)


def get_json(client: httpx.Client, url: str, params: dict | None = None):
    r = client.get(url, params=params, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    return r.json()


def post_json(client: httpx.Client, url: str, body: dict):
    r = client.post(url, json=body, timeout=REQUEST_TIMEOUT)
    r.raise_for_status()
    return r.json()


def pay_of(desc: str) -> str:
    m = PAY.search(desc or "")
    return m.group(0) if m else ""


def remote_of(location: str, flag: bool | None = None) -> str:
    if flag or re.search(r"remote", location or "", re.I):
        return "yes"
    return "unstated"
