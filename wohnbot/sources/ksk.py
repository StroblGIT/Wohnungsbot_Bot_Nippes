"""KSK-Immobilien (Makler der Kreissparkasse Köln) über die offene WordPress-REST-API."""
from __future__ import annotations

import html
from typing import Any

from ..geo import split_koeln_location
from ..models import Listing
from .base import Http, parse_number, register

API = "https://www.ksk-immobilien.de/wp-json/wp/v2/estate"
FIELDS = "id,link,title,objektnr,objektart,vermarktungsart,kaufpreis,mietpreis,ort,zimmer,wohnflaeche,image"
MAX_PAGES = 15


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
    return parse(items)
