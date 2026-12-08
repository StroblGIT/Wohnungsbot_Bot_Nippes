"""KSK-Immobilien (Makler der Kreissparkasse Köln) über die offene WordPress-REST-API."""
from __future__ import annotations

import html
import logging
from typing import Any

from bs4 import BeautifulSoup

from ..geo import split_koeln_location
from ..models import Listing
from .base import Http, enrich_from_details, parse_number, register

log = logging.getLogger("wohnbot")

API = "https://www.ksk-immobilien.de/wp-json/wp/v2/estate"
FIELDS = "id,link,title,objektnr,objektart,vermarktungsart,kaufpreis,mietpreis,ort,zimmer,wohnflaeche,image"
MAX_PAGES = 15
MAX_DETAIL_LOOKUPS = 40   # pro Lauf; beim ersten Lauf ~25, danach nur neue Anzeigen


def parse(items: list[dict[str, Any]]) -> list[Listing]:
    out = []
    for it in items:
        if str(it.get("objektart", "")).lower() != "wohnung":
            continue
        ort = str(it.get("ort") or "")
        if not ort.startswith("Köln"):
            continue
        postcode, district = split_koeln_location(ort)
        is_buy = str(it.get("vermarktungsart", "")).lower() == "kauf"
        title = it.get("title", "")
        if isinstance(title, dict):
            title = title.get("rendered", "")
        out.append(Listing(
            source="ksk",
            source_id=str(it.get("objektnr") or it.get("id")),
            url=it.get("link", ""),
            title=html.unescape(title),
            kind="kauf" if is_buy else "miete",
            price=parse_number(it.get("kaufpreis") if is_buy else it.get("mietpreis")),
            price_type="kauf" if is_buy else "kalt",   # Mietpreis = Kaltmiete (Annahme)
            rooms=parse_number(it.get("zimmer")),
            sqm=float(it["wohnflaeche"]) if it.get("wohnflaeche") else None,
            address=ort,
            postcode=postcode,
            district=district,
            offer_type="bank",
            image_url=it.get("image") or "",
        ))
    return out


def parse_detail_location(html_text: str) -> str:
    """Liest die Zeile 'Lage' der Detailseite, z. B. '51105 Köln' oder '50737 Köln / Nippes'."""
    soup = BeautifulSoup(html_text, "lxml")
    for pair in soup.select(".dhsv_estate_page_fieldpair"):
        spans = pair.find_all("span")
        if len(spans) >= 2 and spans[0].get_text(strip=True) == "Lage":
            return " ".join(spans[1].get_text(" ").split())
    return ""


def parse_detail(html_text: str) -> dict[str, Any]:
    lage = parse_detail_location(html_text)
    if not lage:
        return {}
    postcode, district = split_koeln_location(lage)
    return {"address": lage, "postcode": postcode, "district": district}


def enrich_locations(listings: list[Listing], cfg: dict[str, Any], http: Http) -> int:
    """Holt für Anzeigen ohne Lage (API sagt nur 'Köln') die PLZ von der Detailseite."""
    return enrich_from_details(listings, cfg, http, parse_detail, MAX_DETAIL_LOOKUPS)


@register("ksk")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    items: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        r = http.get(API, params={"per_page": 100, "page": page, "_fields": FIELDS})
        batch = r.json()
        items.extend(batch)
        total_pages = int(r.headers.get("X-WP-TotalPages", page))
        if page >= total_pages or not batch:
            break
    listings = parse(items)
    n = enrich_locations(listings, cfg, http)
    log.info("ksk: %d Detailseiten für die Lage abgerufen", n)
    return listings
