"""Apartments B2B: möblierte Wohnungen auf Zeit, eigene Nippes-Seite.

Preise sind "mtl. incl. Nebenkosten, zzgl. Strom" -> als Warmmiete behandelt.
"""
from __future__ import annotations

from typing import Any

from bs4 import BeautifulSoup

from ..geo import split_koeln_location
from ..models import Listing
from .base import Http, parse_number, register

URL = "https://apartments-b2b.com/wohnen-in-koeln/moeblierte-wohnungen-koeln-nippes/"


def _text(el) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


def parse(html: str) -> list[Listing]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    seen: set[str] = set()   # die Seite enthält jedes Angebot mehrfach (Raster/Liste/Karte)
    for item in soup.select(".tm-property__item[data-property-id]"):
        a = item.select_one(".tm-property__title a")
        if not a or item["data-property-id"] in seen:
            continue
        seen.add(item["data-property-id"])
        addr = item.get("data-property-address", "").replace(", Deutschland", "")
        postcode, _ = split_koeln_location(addr)
        price_box = item.select_one("div.tm-property__price")
        price = _text(price_box.select_one(".tm-property__price-value")) if price_box else ""
        district = _text(item.select_one("h3.tm-property__price"))
        status = _text(item.select_one(".tm-property__status"))
        out.append(Listing(
            source="apartmentsb2b",
            source_id=item["data-property-id"],
            url=a["href"],
            title=_text(a),
            kind="miete",
            price=parse_number(price),
            price_type="warm",
            rooms=parse_number(_text(item.select_one(".tm-property__attributes-bedrooms"))),
            sqm=parse_number(_text(item.select_one(".tm-property__attributes-area"))),
            address=addr,
            postcode=postcode,
            district=district,
            offer_type="moebliert",
            description=" ".join(x for x in [status, _text(item.select_one(".tm-property__excerpt"))] if x),
            flags=["moebliert_auf_zeit"],
        ))
    return out


@register("apartmentsb2b")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    return parse(http.get(URL).text)
