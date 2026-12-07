"""immobilien.sparkasse.de: bundesweites Sparkassen-Portal, Umkreissuche um Nippes.

Die Daten stehen als JSON im <script id="__NEXT_DATA__">. Das Portal mischt auch
"immowelt-Kooperationsangebote" bei; die laufen über die Duplikat-Erkennung.
"""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from ..geo import NIPPES_CENTER, in_nippes_bbox
from ..models import Listing
from .base import Http, parse_number, register

BASE = "https://immobilien.sparkasse.de/immobilien/treffer"
PER_PAGE = 10
MAX_PAGES = 15


def search_url(kind: str, crit: dict[str, Any], page: int) -> str:
    lat, lng = NIPPES_CENTER
    params = {
        "estateTypeGroupingId": 403,          # Wohnungen
        "marketingType": "buy" if kind == "kauf" else "rent",
        "perimeter": 2,
        "sortBy": "date_desc",
        "usageType": "residential",
        "zipCityEstateId": f"{lat}/{lng}/0__Köln-Nippes",
        "page": page,
    }
    if kind == "kauf":
        params["maxPrice"] = crit["buy"]["max_price"]
    else:
        params["maxRent"] = crit["rent"]["max_warm"]
    return f"{BASE}?{urlencode(params)}"


def _fact(est: dict[str, Any], name: str) -> float | None:
    for f in est.get("mainFacts") or []:
        if f.get("name") == name:
            # "numeric" ist bei Nachkommastellen x100 -> lieber den Text parsen
            return parse_number(f.get("value"))
    return None


def parse(html: str) -> tuple[list[Listing], int]:
    soup = BeautifulSoup(html, "lxml")
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag or not tag.string:
        raise ValueError("__NEXT_DATA__ nicht gefunden (Seitenstruktur geändert?)")
    props = json.loads(tag.string)["props"]["pageProps"]
    estates = props.get("firstPageEstates") or []
    total = int(props.get("totalItems") or 0)
    out = []
    for e in estates:
        is_buy = e.get("marketingType") == "buy"
        price_label = ((e.get("priceData") or {}).get("label") or "").lower()
        title = e.get("title") or ""
        lat, lng = e.get("lat"), e.get("lng")
        flags = []
        if "nippes" in title.lower():
            district = "Nippes"
        elif in_nippes_bbox(lat, lng):
            district = "Nippes"
            flags.append("lage_geschaetzt")
        else:
            district = "Umkreis 2 km"   # darf das Wort "Nippes" NICHT enthalten (Filter!)
        origin = ", ".join(c.get("label", "") for c in e.get("eyeCatcher") or [] if c.get("label"))
        l = Listing(
            source="sparkasse",
            source_id=str(e["id"]),
            url=f"https://immobilien.sparkasse.de/expose/{e['id']}.html",
            title=title,
            kind="kauf" if is_buy else "miete",
            price=(e.get("priceData") or {}).get("numeric"),
            price_type="kauf" if is_buy else ("warm" if "warm" in price_label else "kalt"),
            rooms=_fact(e, "roomNumber"),
            sqm=_fact(e, "livingSpace"),
            address=e.get("subtitle") or "",
            district=district,
            offer_type="bank",
            description=origin,
            image_url=(e.get("images") or [""])[0],
            flags=flags,
        )
        out.append(l)
    return out, total


@register("sparkasse")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    crit = cfg["criteria"]
    out: list[Listing] = []
    kinds = [k for k, on in (("kauf", crit["buy"]["enabled"]), ("miete", crit["rent"]["enabled"])) if on]
    for kind in kinds:
        page = 1
        while page <= MAX_PAGES:
            listings, total = parse(http.get(search_url(kind, crit, page)).text)
            out.extend(listings)
            if not listings or page * PER_PAGE >= total:
                break
            page += 1
    return out
