"""Ohne-Makler.net: private Anbieter, Wohnungen in Köln (Kauf und Miete)."""
from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup

from ..geo import split_koeln_location
from ..models import Listing
from .base import Http, paginate, parse_number, register

URLS = {
    "kauf": "https://www.ohne-makler.net/immobilien/wohnung-kaufen/nordrhein-westfalen/koln/",
    "miete": "https://www.ohne-makler.net/immobilien/wohnung-mieten/nordrhein-westfalen/koln/",
}
MAX_PAGES = 4


def _text(el) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


def parse(html: str, kind: str) -> list[Listing]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    for card in soup.select('a[href^="/immobilie/"][data-om-id]'):
        om_type = (card.get("data-om-type") or "").upper()
        card_kind = "kauf" if om_type in ("SELL", "SALE") else "miete" if om_type == "RENT" else kind
        addr = next((s for s in card.stripped_strings if re.search(r"\b5\d{4}\s+Köln", s)), "")
        postcode, district = split_koeln_location(addr)
        rooms_el = card.select_one('div[title="Zimmer"] span') or card.select_one('[title="Zimmer"]')
        sqm_el = card.select_one('div[title="Wohnfläche"] span') or card.select_one('[title="Wohnfläche"]')
        out.append(Listing(
            source="ohnemakler",
            source_id=card["data-om-id"],
            url="https://www.ohne-makler.net" + card["href"],
            title=_text(card.select_one("h4")),
            kind=card_kind,
            price=parse_number(_text(card.select_one("span.text-primary-500"))),
            price_type="kauf" if card_kind == "kauf" else "kalt",
            rooms=parse_number(_text(rooms_el)),
            sqm=parse_number(_text(sqm_el)),
            address=addr,
            postcode=postcode,
            district=district,
            offer_type="privat",
        ))
    return out


@register("ohnemakler")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    crit = cfg["criteria"]
    out: list[Listing] = []
    for kind, url in URLS.items():
        if (kind == "kauf" and not crit["buy"]["enabled"]) or (kind == "miete" and not crit["rent"]["enabled"]):
            continue
        out.extend(paginate(
            http,
            lambda p, u=url: u if p == 1 else f"{u}?page={p}",
            lambda html, k=kind: parse(html, k),
            MAX_PAGES,
        ))
    return out
