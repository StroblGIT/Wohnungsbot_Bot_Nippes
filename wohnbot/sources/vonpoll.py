"""Von Poll Immobilien: Wohnungen in Köln (Kauf und Miete), statisches HTML."""
from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup

from ..geo import split_koeln_location
from ..models import Listing
from .base import Http, paginate, parse_number, register

URLS = {
    "kauf": "https://www.von-poll.com/de/wohnung-kaufen/koeln",
    "miete": "https://www.von-poll.com/de/wohnung-mieten/koeln",
}
MAX_PAGES = 6


def _text(el) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


def parse(html: str, kind: str) -> list[Listing]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    for card in soup.select("a.property-card"):
        href = card.get("href", "")
        m = re.search(r"-(\d{6,})/?$", href)
        if not m:
            continue
        addr = _text(card.select_one(".property-address"))
        postcode, district = split_koeln_location(addr)
        specs = [_text(s) for s in card.select(".property-specs__item")]
        rooms = next((parse_number(s) for s in specs if "Zi" in s), None)
        sqm = next((parse_number(s) for s in specs if "m²" in s), None)
        out.append(Listing(
            source="vonpoll",
            source_id=m.group(1),
            url=href if href.startswith("http") else "https://www.von-poll.com" + href,
            title=_text(card.select_one(".property-title")),
            kind=kind,
            price=parse_number(_text(card.select_one(".property-price__currency"))),
            price_type="kauf" if kind == "kauf" else "kalt",
            rooms=rooms,
            sqm=sqm,
            address=addr,
            postcode=postcode,
            district=district,
            offer_type="makler",
        ))
    return out


@register("vonpoll")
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
