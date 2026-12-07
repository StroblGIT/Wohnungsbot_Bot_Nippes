"""GAG Immobilien AG (städtische Wohnungsgesellschaft Köln): freie Mietwohnungen."""
from __future__ import annotations

from typing import Any

from bs4 import BeautifulSoup

from ..geo import split_koeln_location
from ..models import Listing
from .base import Http, parse_number, register

URL = "https://www.gag-koeln.de/immobiliensuche/wohnung-mieten"


def _text(el) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


def parse(html: str) -> list[Listing]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    for card in soup.select("div.appartment"):
        link = card.select_one('a[href*="/immobiliensuche/"]')
        if not link:
            continue
        href = link["href"]
        addr = _text(card.select_one(".appartment__address"))
        postcode, district = split_koeln_location(addr)
        details = {}
        for item in card.select(".appartment__details__item"):
            label = _text(item.select_one("small")).lower()
            details[label] = _text(item.select_one("span"))
        facilities = [_text(f) for f in card.select(".appartment__facilities__item")]
        out.append(Listing(
            source="gag",
            source_id=href.rstrip("/").rsplit("/", 1)[-1],
            url=href if href.startswith("http") else "https://www.gag-koeln.de" + href,
            title=_text(card.select_one(".appartment__header")),
            kind="miete",
            price=parse_number(details.get("gesamtmiete") or details.get("warmmiete")),
            price_type="warm" if ("gesamtmiete" in details or "warmmiete" in details) else "kalt",
            rooms=parse_number(details.get("zimmer")),
            sqm=parse_number(details.get("wohnfläche")),
            address=addr,
            postcode=postcode,
            district=district,
            offer_type="kommunal",
            description="Ausstattung: " + ", ".join(facilities) if facilities else "",
        ))
    return out


@register("gag")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    return parse(http.get(URL).text)
