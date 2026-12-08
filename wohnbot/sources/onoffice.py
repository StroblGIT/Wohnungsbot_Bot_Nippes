"""Makler-Webseiten mit dem WordPress-Plugin "onOffice for WP-Websites".

Viele Makler nutzen dieses Plugin. Die Ergebnisliste hat immer dieselbe Struktur:
  div.oo-listobjectwrap
    a[href*=immobilien-detailseite]            -> Exposé
    .oo-listtitle                              -> Titel
    .oo-listtd, .oo-listtd, ...                -> abwechselnd Feldname / Wert
Blättern über ?page_of_id_<N>=<seite>.

Einen weiteren onOffice-Makler fügt man unten in BROKERS hinzu und trägt den Namen
in config.yaml unter sources ein.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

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
}
MAX_PAGES = 15


def _text(el) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


def _fields(wrap) -> dict[str, str]:
    cells = [_text(td) for td in wrap.select(".oo-listtd")]
    return {cells[i].lower(): cells[i + 1] for i in range(0, len(cells) - 1, 2)}


def parse(html: str, source: str) -> list[Listing]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    for wrap in soup.select(".oo-listobjectwrap"):
        link = wrap.select_one('a[href*="detailseite"]') or wrap.select_one("a.oo-details-btn") or wrap.find("a", href=True)
        if not link:
            continue
        href = link["href"]
        f = _fields(wrap)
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

        m = re.search(r"detailseite/(\d+)", href)
        sid = m.group(1) if m else urlsplit(href).path.strip("/").rsplit("/", 1)[-1]
        img = ""
        style = (wrap.select_one(".oo-listimage") or {}).get("style", "") if wrap.select_one(".oo-listimage") else ""
        mi = re.search(r"url\(([^)]+)\)", style)
        if mi:
            img = mi.group(1).strip("'\"")

        out.append(Listing(
            source=source,
            source_id=sid,
            url=href,
            title=_text(wrap.select_one(".oo-listtitle")),
            kind=kind,
            price=parse_number(price),
            price_type=ptype,
            rooms=parse_number(f.get("anzahl zimmer") or f.get("zimmer")),
            sqm=parse_number(f.get("wohnfläche")),
            address=loc,
            postcode=postcode,
            district=district,
            offer_type="makler",
            image_url=img,
        ))
    return out


def _page_param(html: str) -> str | None:
    m = re.search(r"[?&](page_of_id_\d+)=\d+", html)
    return m.group(1) if m else None


def fetch_broker(name: str, http: Http) -> list[Listing]:
    out: list[Listing] = []
    seen: set[str] = set()
    for base_url in BROKERS[name]["urls"]:
        first = http.get(base_url).text
        param = _page_param(first)
        for page in range(1, MAX_PAGES + 1):
            html = first if page == 1 else http.get(f"{base_url}?{param}={page}").text
            fresh = [l for l in parse(html, name) if l.source_id not in seen]
            seen.update(l.source_id for l in fresh)
            out.extend(fresh)
            # Weiter, solange die Seite auf die nächste verlinkt. (Seiten mit nur Häusern
            # liefern 0 Wohnungen, sind aber kein Ende der Liste.)
            if not param or f"{param}={page + 1}" not in html:
                break
    return out


def _make(name: str):
    def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
        return fetch_broker(name, http)
    fetch.__name__ = f"fetch_{name}"
    return register(name)(fetch)


for _name in BROKERS:
    _make(_name)
