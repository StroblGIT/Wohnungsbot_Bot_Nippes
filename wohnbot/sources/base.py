"""Gemeinsame Basis für Quellen-Adapter."""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Callable
from urllib import robotparser
from urllib.parse import urlsplit

import requests

from ..config import DATA_DIR
from ..models import Listing

log = logging.getLogger("wohnbot")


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
        for attempt in (1, 2):
            wait = self.delay * attempt - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            try:
                r = self.session.request(method, url, timeout=self.timeout, **kw)
            except (requests.ConnectionError, requests.Timeout):
                self._last = time.monotonic()
                if attempt == 2:
                    raise
                continue          # ein zweiter Versuch nach doppelter Pause
            self._last = time.monotonic()
            r.raise_for_status()
            return r
        raise RuntimeError("unreachable")

    def get(self, url: str, **kw: Any) -> requests.Response:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw: Any) -> requests.Response:
        return self.request("POST", url, **kw)


class DetailCache:
    """Gemerkte Angaben von Detailseiten: data/detail_cache.json {listing_id: {feld: wert}}.

    Damit wird jede Detailseite nur einmal abgerufen. Ein leeres dict bedeutet
    "abgerufen, aber nichts gefunden".
    """

    def __init__(self, path: Path | None = None):
        self.path = path or DATA_DIR / "detail_cache.json"
        self.data: dict[str, dict[str, Any]] = {}
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        self._dirty = False

    def get(self, key: str) -> dict[str, Any] | None:
        return self.data.get(key)

    def set(self, key: str, value: dict[str, Any]) -> None:
        self.data[key] = value
        self._dirty = True

    def prune(self, keep_prefix: str, alive: set[str]) -> None:
        """Vergisst Einträge einer Quelle, deren Anzeige nicht mehr online ist."""
        dead = [k for k in self.data if k.startswith(keep_prefix) and k not in alive]
        for k in dead:
            del self.data[k]
        if dead:
            self._dirty = True

    def save(self) -> None:
        if self._dirty:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                                 encoding="utf-8")
            self._dirty = False


def apply_details(listing: Listing, info: dict[str, Any]) -> None:
    """Übernimmt Angaben von der Detailseite (nur nicht-leere Werte, Felder des Datenmodells)."""
    for k, v in info.items():
        if not k.startswith("_") and v not in (None, "") and hasattr(listing, k):
            setattr(listing, k, v)


def enrich_from_details(
    listings: list[Listing],
    cfg: dict[str, Any],
    http: "Http",
    parse_detail: Callable[[str], dict[str, Any]],
    max_lookups: int = 40,
    need: Callable[[Listing], bool] = lambda l: not (l.postcode or l.district),
) -> int:
    """Holt für Anzeigen, denen etwas fehlt (Standard: die Lage), die Detailseite.

    Abgerufen wird nur, wenn die Anzeige sonst alle Kriterien erfüllt. Ergebnisse
    landen im DetailCache. Gibt die Zahl der neu abgerufenen Seiten zurück.
    """
    from ..filter import evaluate  # hier importiert, um Zyklen zu vermeiden

    crit = {**cfg["criteria"], "keep_unknown_location": True}
    cache = DetailCache()
    fetched = 0
    for l in listings:
        if not need(l):
            continue
        info = cache.get(l.id)
        if info is None:
            if fetched >= max_lookups or not evaluate(l, crit).keep:
                continue
            try:
                info = parse_detail(http.get(l.url).text)
            except Exception as e:  # eine kaputte Detailseite darf die Quelle nicht stoppen
                log.warning("Detailseite %s: %s", l.url, e)
                continue
            cache.set(l.id, info)
            fetched += 1
        apply_details(l, info)
    cache.save()
    return fetched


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
