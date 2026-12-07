"""Gemeinsame Basis für Quellen-Adapter."""
from __future__ import annotations

import re
import time
from typing import Any, Callable
from urllib import robotparser
from urllib.parse import urlsplit

import requests

from ..models import Listing


class Http:
    """Höflicher HTTP-Client: fester User-Agent, Pause zwischen Anfragen, robots.txt."""

    def __init__(self, cfg: dict[str, Any]):
        h = cfg.get("http", {})
        self.delay = h.get("delay_seconds", 3)
        self.timeout = h.get("timeout_seconds", 30)
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": h.get("user_agent", "wohnungsbot-nippes/0.1"),
            "Accept-Language": "de-DE,de;q=0.9",
        })
        self._last = 0.0
        self._robots: dict[str, robotparser.RobotFileParser] = {}

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        rp = self._robots.get(base)
        if rp is None:
            rp = robotparser.RobotFileParser()
            try:
                r = self.session.get(base + "/robots.txt", timeout=self.timeout)
                rp.parse(r.text.splitlines() if r.ok else [])
            except requests.RequestException:
                rp.parse([])
            self._robots[base] = rp
        return rp.can_fetch(self.session.headers["User-Agent"], url)

    def request(self, method: str, url: str, **kw: Any) -> requests.Response:
        if not self.allowed(url):
            raise PermissionError(f"robots.txt verbietet {url}")
        wait = self.delay - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        r = self.session.request(method, url, timeout=self.timeout, **kw)
        self._last = time.monotonic()
        r.raise_for_status()
        return r

    def get(self, url: str, **kw: Any) -> requests.Response:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw: Any) -> requests.Response:
        return self.request("POST", url, **kw)


def paginate(http: "Http", page_url: Callable[[int], str], parse: Callable[[str], list[Listing]],
             max_pages: int) -> list[Listing]:
    """Blättert, bis eine Seite nichts Neues liefert, 404 kommt oder max_pages erreicht ist."""
    out: list[Listing] = []
    seen: set[str] = set()
    for page in range(1, max_pages + 1):
        try:
            html = http.get(page_url(page)).text
        except requests.HTTPError as e:
            if page > 1 and e.response is not None and e.response.status_code == 404:
                break
            raise
        fresh = [l for l in parse(html) if l.source_id not in seen]
        if not fresh:
            break
        seen.update(l.source_id for l in fresh)
        out.extend(fresh)
    return out


# --- Registry -------------------------------------------------------------

FetchFn = Callable[[dict[str, Any], Http], list[Listing]]
REGISTRY: dict[str, FetchFn] = {}


def register(name: str) -> Callable[[FetchFn], FetchFn]:
    def deco(fn: FetchFn) -> FetchFn:
        REGISTRY[name] = fn
        return fn
    return deco


# --- Parse-Helfer ---------------------------------------------------------

def parse_number(text: str | None) -> float | None:
    """'1.234,56 €' -> 1234.56, '3,5 Zi.' -> 3.5, '85 m²' -> 85.0"""
    if not text:
        return None
    m = re.search(r"\d[\d.\s]*(?:,\d+)?", str(text))
    if not m:
        return None
    s = m.group(0).replace(" ", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None
