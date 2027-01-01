"""Makler-Webseiten mit dem WordPress-Plugin "onOffice for WP-Websites".

Viele Makler nutzen dieses Plugin. Die Ergebnisliste hat immer dieselbe Struktur:
  div.oo-listobjectwrap
    a[href*=immobilien-detailseite]            -> Exposé
    .oo-listtitle                              -> Titel
    .oo-listtd, .oo-listtd, ...                -> abwechselnd Feldname / Wert
    .oo-listimage.estate-status > span         -> Status-Band ("verkauft", "Referenz", "Reserviert")
Blättern über ?page_of_id_<N>=<seite> (Standard) oder über den Pfad .../page/<N>/
(Schlüssel "paging": "path", z. B. BP Immobilien).

Objekte mit Status-Band "Referenz", "verkauft" oder "vermietet" werden übersprungen
(Schlüssel "skip_status" je Makler überschreibt die Liste). "link_to_list": True verlinkt
die Angebotsliste statt des Exposés (für Makler mit kaputten Exposé-Links).

Einen weiteren onOffice-Makler fügt man unten in BROKERS hinzu und trägt den Namen
in config.yaml unter sources ein.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup

from ..geo import split_koeln_location
from ..models import Listing
from .base import Http, parse_number, register

BROKERS: dict[str, dict[str, Any]] = {
    "roehricht": {
        "label": "Röhricht Immobilien",
        "urls": ["https://www.roehricht-immobilien.de/immobilien-angebote/"],
    },
    "cityhouse": {
        "label": "Cityhouse Immobilien",
        "urls": [
            "https://www.cityhouse-immobilien.de/immobilien-zum-kauf/",
            "https://www.cityhouse-immobilien.de/immobilien-zur-miete/",
        ],
    },
    "phoenix": {
        "label": "Phönix Handelshaus",
        "urls": ["https://phoenix-handelshaus.de/immobilienangebote-koeln-phoenix-handelshaus/"],
        # Die Exposé-Links der Seite führen ins Leere (Detailseite ?page_id=942 -> 404,
        # Stand 2027-01-01), daher auf die Angebotsliste verlinken.
        "link_to_list": True,
    },
    # Die Liste mischt aktuelle Objekte und Referenzen auf ALLEN Seiten (auch die letzte
    # Seite hat wieder aktuelle Objekte), daher wird komplett durchgeblättert
    # (Stand 2027-01: 16 Seiten à 20 Objekte, davon ~90 % Referenzen).
    "bpimmobilien": {
        "label": "BP Immobilien (Böhm & Plaßmann)",
        "urls": ["https://bpimmobilien.de/immobilien-filter/"],
        "paging": "path",
        "max_pages": 20,
    },
}
MAX_PAGES = 15
# Status-Bänder, die "nicht mehr zu haben" bedeuten (klein geschrieben). "Reserviert" bleibt drin.
SKIP_STATUS: tuple[str, ...] = ("referenz", "verkauft", "vermietet")
# Manche Makler schreiben den Status zusätzlich groß vor den Titel ("VERMIETET Gut geschnittene ...").
_STATUS_TITLE = re.compile(r"\s*(VERKAUFT|VERMIETET|REFERENZ)\b")


def _text(el) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


def _fields(wrap) -> dict[str, str]:
    cells = [_text(td) for td in wrap.select(".oo-listtd")]
    return {cells[i].lower(): cells[i + 1] for i in range(0, len(cells) - 1, 2)}


def status_of(wrap) -> str:
    """Text des Status-Bands auf dem Vorschaubild ('' wenn keins), klein geschrieben."""
    parts = {_text(sp) for sp in wrap.select(".oo-listimage span, .estate-status span")}
    return " ".join(sorted(p for p in parts if p)).lower()


def is_inactive(wrap, title: str, skip_status: tuple[str, ...] = SKIP_STATUS) -> bool:
    """Referenz / verkauft / vermietet? (Status-Band oder Großbuchstaben-Präfix im Titel)"""
    if not skip_status:
        return False
    status = status_of(wrap)
    if any(s in status for s in skip_status):
        return True
    return bool(_STATUS_TITLE.match(title))


def object_id(href: str) -> str:
    """Stabile Objekt-ID aus dem Exposé-Link.

    '.../immobilien-detailseite/373-freistehendes-.../'                 -> '373'
    '.../immobiliendetailansicht/1653-renovierte-.../'                   -> '1653'
    'https://phoenix-handelshaus.de/9169-zuverlaessige-...?page_id=942'  -> '9169'
    """
    m = re.search(r"detail\w*/(\d+)", href)
    if m:
        return m.group(1)
    last = urlsplit(href).path.strip("/").rsplit("/", 1)[-1]
    m = re.match(r"(\d+)-", last)
    return m.group(1) if m else last


def _image(wrap) -> str:
    box = wrap.select_one(".oo-listimage")
    if not box:
        return ""
    mi = re.search(r"url\(([^)]+)\)", box.get("style", ""))
    if mi:
        return mi.group(1).strip("'\"")
    img = box.find("img", src=True)          # neuere Plugin-Versionen: <picture><img src=...>
    return img["src"] if img else ""


def parse_page(html: str, source: str,
               skip_status: tuple[str, ...] = SKIP_STATUS) -> tuple[list[Listing], set[str]]:
    """Wie parse(), liefert zusätzlich Schlüssel ALLER Objekte der Seite (auch Referenzen,
    Häuser usw.). Daran erkennt das Blättern, ob eine Seite überhaupt etwas Neues zeigt."""
    soup = BeautifulSoup(html, "lxml")
    out: list[Listing] = []
    keys: set[str] = set()
    for wrap in soup.select(".oo-listobjectwrap"):
        f = _fields(wrap)
        title = _text(wrap.select_one(".oo-listtitle"))
        keys.add(f.get("immonr") or title)
        if is_inactive(wrap, title, skip_status):
            continue                       # Referenz / verkauft / vermietet
        link = wrap.select_one('a[href*="detailseite"]') or wrap.select_one("a.oo-details-btn") or wrap.find("a", href=True)
        if not link:
            continue
        href = link["href"]
        objektart = f.get("objektart", "").lower()
        if objektart and objektart != "wohnung":
            continue                       # Häuser, Gewerbe, Grundstücke überspringen

        if "kaufpreis" in f:
            kind, price, ptype = "kauf", f["kaufpreis"], "kauf"
        elif "warmmiete" in f or "gesamtmiete" in f:
            kind, price, ptype = "miete", f.get("warmmiete") or f.get("gesamtmiete"), "warm"
        elif "kaltmiete" in f or "nettokaltmiete" in f:
            kind, price, ptype = "miete", f.get("kaltmiete") or f.get("nettokaltmiete"), "kalt"
        elif "pauschalmiete" in f:
            kind, price, ptype = "miete", f["pauschalmiete"], "warm"
        else:
            v = f.get("vermarktungsart", "").lower()
            kind, price, ptype = ("kauf" if v == "kauf" else "miete" if v else ""), None, ""

        ort = f.get("ort", "")
        plz = f.get("plz", "")
        loc = f"{plz} {ort}".strip()
        postcode, district = split_koeln_location(loc)
        if not district and ort and not ort.startswith("Köln"):
            district = ort                 # anderer Ort (z. B. "Bergisch Gladbach") -> Filter verwirft

        out.append(Listing(
            source=source,
            source_id=object_id(href),
            url=href,
            title=title,
            kind=kind,
            price=parse_number(price),
            price_type=ptype,
            rooms=parse_number(f.get("anzahl zimmer") or f.get("zimmer")),
            sqm=parse_number(f.get("wohnfläche")),
            address=loc,
            postcode=postcode,
            district=district,
            offer_type="makler",
            image_url=_image(wrap),
        ))
    return out, keys


def parse(html: str, source: str, skip_status: tuple[str, ...] = SKIP_STATUS) -> list[Listing]:
    return parse_page(html, source, skip_status)[0]


def _page_param(html: str) -> str | None:
    m = re.search(r"[?&](page_of_id_\d+)=\d+", html)
    return m.group(1) if m else None


def path_page_url(base_url: str, page: int) -> str:
    """'https://x.de/immobilien-filter/', 3 -> 'https://x.de/immobilien-filter/page/3/'"""
    return base_url if page == 1 else f"{base_url.rstrip('/')}/page/{page}/"


def _fetch_query_paged(base_url: str, name: str, skip: tuple[str, ...], max_pages: int,
                       http: Http, seen: set[str]) -> list[Listing]:
    out: list[Listing] = []
    first = http.get(base_url).text
    param = _page_param(first)
    for page in range(1, max_pages + 1):
        html = first if page == 1 else http.get(f"{base_url}?{param}={page}").text
        fresh = [l for l in parse(html, name, skip) if l.source_id not in seen]
        seen.update(l.source_id for l in fresh)
        out.extend(fresh)
        # Weiter, solange die Seite auf die nächste verlinkt. (Seiten mit nur Häusern
        # liefern 0 Wohnungen, sind aber kein Ende der Liste.)
        if not param or f"{param}={page + 1}" not in html:
            break
    return out


def _fetch_path_paged(base_url: str, name: str, skip: tuple[str, ...], max_pages: int,
                      http: Http, seen: set[str]) -> list[Listing]:
    """Blättern über .../page/N/. Ende: Seite ohne (neue) Objekte, 404, kein Link auf
    die nächste Seite oder max_pages. Seiten mit nur Referenzen beenden das Blättern
    NICHT (bei BP folgen danach wieder aktuelle Objekte)."""
    out: list[Listing] = []
    seen_keys: set[str] = set()
    for page in range(1, max_pages + 1):
        try:
            html = http.get(path_page_url(base_url, page)).text
        except requests.HTTPError as e:
            if page > 1 and e.response is not None and e.response.status_code == 404:
                break
            raise
        listings, keys = parse_page(html, name, skip)
        if not keys - seen_keys:
            break                          # leere Seite oder Wiederholung einer früheren
        seen_keys |= keys
        fresh = [l for l in listings if l.source_id not in seen]
        seen.update(l.source_id for l in fresh)
        out.extend(fresh)
        if f"/page/{page + 1}/" not in html:
            break
    return out


def fetch_broker(name: str, http: Http) -> list[Listing]:
    b = BROKERS[name]
    skip = tuple(b.get("skip_status", SKIP_STATUS))
    max_pages = b.get("max_pages", MAX_PAGES)
    fetch_urls = _fetch_path_paged if b.get("paging") == "path" else _fetch_query_paged
    out: list[Listing] = []
    seen: set[str] = set()
    for base_url in b["urls"]:
        got = fetch_urls(base_url, name, skip, max_pages, http, seen)
        if b.get("link_to_list"):
            for l in got:
                l.url = base_url           # Exposé-Links des Maklers kaputt -> Liste verlinken
        out.extend(got)
    return out


def _make(name: str):
    def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
        return fetch_broker(name, http)
    fetch.__name__ = f"fetch_{name}"
    return register(name)(fetch)


for _name in BROKERS:
    _make(_name)
