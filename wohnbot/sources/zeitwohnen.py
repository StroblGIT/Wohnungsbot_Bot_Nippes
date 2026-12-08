"""zeitwohnen.de: möblierte Wohnungen auf Zeit in Köln (Pauschalmiete inkl. Nebenkosten).

Die angebliche Nippes-Seite filtert nicht wirklich, daher wird die ganze Köln-Liste
gelesen. Viele Karten nennen nur "Köln" ohne Stadtteil; für passende Angebote wird die
PLZ von der Detailseite geholt.
"""
from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup

from ..models import Listing
from .base import Http, enrich_from_details, paginate, parse_number, register

URL = "https://www.zeitwohnen.de/moeblierte-wohnungen-koeln/"
MAX_PAGES = 10


def _text(el) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


def parse(html: str) -> list[Listing]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    for card in soup.select(".inx-property-list-item--card"):
        a = card.select_one(".inx-property-list-item__title a") or card.select_one("a[href]")
        href = a["href"].split("?")[0]
        m = re.search(r"(?:objekt|rental)-(\d+)", href)
        if not m:
            continue
        loc = _text(card.select_one(".inx-property-list-item__location"))
        district = loc.split("·", 1)[1].strip() if "·" in loc else ""
        sqm = rooms = None
        for div in card.select(".inx-property-list-item__core-details > div"):
            icon = " ".join(div.find("i").get("class", [])) if div.find("i") else ""
            if "flaticon-size" in icon:
                sqm = parse_number(_text(div))
            elif "flaticon-blueprint" in icon:
                rooms = parse_number(_text(div))
        out.append(Listing(
            source="zeitwohnen",
            source_id=m.group(1),
            url=href,
            title=_text(card.select_one(".inx-property-list-item__title")),
            kind="miete",
            price=parse_number(_text(card.select_one(".inx-property-list-item__property-price"))),
            price_type="warm",              # Pauschalmiete inkl. Nebenkosten
            rooms=rooms,
            sqm=sqm,
            address=loc,
            district=district,
            offer_type="moebliert",
            flags=["moebliert_auf_zeit"],
        ))
    return out


def parse_detail(html_text: str) -> dict[str, Any]:
    text = " ".join(BeautifulSoup(html_text, "lxml").get_text(" ").split())
    m = re.search(r"\b(5\d{4})\s+Köln\b", text)
    return {"postcode": m.group(1), "address": f"{m.group(1)} Köln"} if m else {}


@register("zeitwohnen")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    listings = paginate(http, lambda p: URL if p == 1 else f"{URL}page/{p}/", parse, MAX_PAGES)
    enrich_from_details(listings, cfg, http, parse_detail, max_lookups=20)
    return listings
