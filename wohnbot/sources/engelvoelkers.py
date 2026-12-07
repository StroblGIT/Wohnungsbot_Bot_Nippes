"""Engel & Völkers: Eigentumswohnungen in Köln (Daten aus __NEXT_DATA__).

Mietwohnungen bietet E&V für Köln derzeit nicht gesondert an.
"""
from __future__ import annotations

import json
from typing import Any

from bs4 import BeautifulSoup

from ..models import Listing
from .base import Http, register

# Eigene Nippes-Seite (inkl. Umgebung, ~10–20 Objekte) statt ganz Köln: dort klappt kein Paging.
URL = "https://www.engelvoelkers.com/de/de/immobilien/res/kaufen/wohnung/nordrhein-westfalen/koeln/nippes"
MAX_PAGES = 5


def parse(html: str) -> tuple[list[Listing], int]:
    soup = BeautifulSoup(html, "lxml")
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag or not tag.string:
        raise ValueError("__NEXT_DATA__ nicht gefunden")
    queries = json.loads(tag.string)["props"]["pageProps"]["dehydratedState"]["queries"]
    data = next(q["state"]["data"] for q in queries
                if isinstance(q.get("state", {}).get("data"), dict) and "listings" in q["state"]["data"])
    out = []
    for item in data.get("listings") or []:
        l = item.get("listing") or {}
        if not l.get("id"):
            continue
        comps = {c.get("placeType"): c.get("text") for c in l.get("addressComponents") or []}
        district = comps.get("sublocality_level_2") or comps.get("sublocality_level_1") or comps.get("sublocality") or ""
        city = comps.get("locality", "")
        price = ((l.get("price") or {}).get("salesPrice") or {}).get("min")
        out.append(Listing(
            source="engelvoelkers",
            source_id=l["id"],
            url=f"https://www.engelvoelkers.com/de/de/exposes/{l['id']}",
            title=(l.get("profile") or {}).get("title", ""),
            kind="kauf",
            price=None if l.get("hasPriceOnRequest") else price,
            price_type="kauf",
            rooms=((l.get("rooms") or {}).get("min")),
            sqm=(((l.get("area") or {}).get("livingSurface") or {}).get("min")),
            address=", ".join(x for x in [city, district] if x),
            district=district if city == "Köln" else (city or district),
            offer_type="makler",
        ))
    return out, int(data.get("listingsTotal") or 0)


@register("engelvoelkers")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    out: list[Listing] = []
    seen: set[str] = set()
    for page in range(1, MAX_PAGES + 1):
        url = URL if page == 1 else f"{URL}?page={page}"
        listings, total = parse(http.get(url).text)
        fresh = [l for l in listings if l.source_id not in seen]
        if not fresh:          # Seite liefert nur Bekanntes -> Paging nicht unterstützt / Ende
            break
        seen.update(l.source_id for l in fresh)
        out.extend(fresh)
        if len(seen) >= total:
            break
    return out
