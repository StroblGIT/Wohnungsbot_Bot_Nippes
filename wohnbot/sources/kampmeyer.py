"""KAMPMEYER Immobilien (Köln/Bonn).

Die Suchseite lädt per JavaScript. Die offene WordPress-REST-API liefert aber Titel und
Links aller Objekte; die Eckdaten stehen auf der (statischen) Detailseite in
.estate-data__table-item. Detailseiten werden nur einmal abgerufen (DetailCache).
"""
from __future__ import annotations

import html
import logging
import re
from typing import Any

from bs4 import BeautifulSoup

from ..geo import split_koeln_location
from ..models import Listing
from .base import DetailCache, Http, apply_details, parse_number, register

log = logging.getLogger("wohnbot")

API = "https://www.kampmeyer.com/wp-json/wp/v2/immobilien"
MAX_PAGES = 5
MAX_DETAIL_LOOKUPS = 80   # erster Lauf verteilt sich ggf. auf 2–3 Tage
# Titel, die sicher keine Wohnung sind -> Detailseite gar nicht erst abrufen
SKIP_TITLE = re.compile(
    r"\b(einfamilienhaus|reihen\w*haus|doppelhaus\w*|mehrfamilienhaus|zweifamilienhaus|bungalow|villa|"
    r"grundstück|baugrundstück|büro\w*|gewerbe\w*|halle|lager\w*|praxis\w*|laden\w*|stellplatz|garage|"
    r"wohn- und geschäftshaus|zinshaus|anlageobjekt|stadthaus)\b", re.I)
HOUSE_TYPES = ("haus", "grundstück", "büro", "gewerbe", "laden", "praxis", "halle", "stellplatz", "garage")


def parse_detail(html_text: str) -> dict[str, Any]:
    soup = BeautifulSoup(html_text, "lxml")
    f: dict[str, str] = {}
    for it in soup.select(".estate-data__table-item"):
        t = it.select_one(".estate-data__table-title")
        c = it.select_one(".estate-data__table-content")
        if t and c:
            key = t.get_text(" ", strip=True).rstrip(":").strip().lower()
            f.setdefault(key, " ".join(c.get_text(" ", strip=True).split()))
    info: dict[str, Any] = {"_type": f.get("objekttyp", "")}
    ort = f.get("ort", "")
    if ort:
        postcode, district = split_koeln_location(ort)
        info.update(postcode=postcode, district=district,
                    address=", ".join(x for x in [f.get("straße", ""), ort] if x))
    info["sqm"] = parse_number(f.get("wohnfläche"))
    info["rooms"] = parse_number(f.get("zimmer") or f.get("anzahl zimmer"))
    if "kaufpreis" in f:
        info.update(kind="kauf", price=parse_number(f["kaufpreis"]), price_type="kauf")
    elif "warmmiete" in f:
        info.update(kind="miete", price=parse_number(f["warmmiete"]), price_type="warm")
    elif "kaltmiete" in f:
        info.update(kind="miete", price=parse_number(f["kaltmiete"]), price_type="kalt")
    if "fahrstuhl" in f:
        info["elevator"] = f["fahrstuhl"].lower().startswith("ja")
    etage = f.get("etage", "")
    if etage:
        info["floor"] = 0 if "erdgeschoss" in etage.lower() else (int(parse_number(etage)) if parse_number(etage) is not None else None)
    if "baujahr" in f and parse_number(f["baujahr"]):
        info["year_built"] = int(parse_number(f["baujahr"]))
    return {k: v for k, v in info.items() if v not in (None, "")}


def is_flat(info: dict[str, Any]) -> bool:
    t = str(info.get("_type", "")).lower()
    return not any(h in t for h in HOUSE_TYPES)


@register("kampmeyer")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    items: list[dict[str, Any]] = []
    for page in range(1, MAX_PAGES + 1):
        r = http.get(API, params={"per_page": 100, "page": page, "_fields": "id,link,title"})
        items.extend(r.json())
        if page >= int(r.headers.get("X-WP-TotalPages", page)):
            break

    cache = DetailCache()
    cache.prune("kampmeyer:", {f"kampmeyer:{it['id']}" for it in items})
    out: list[Listing] = []
    fetched = 0
    for it in items:
        title = html.unescape((it.get("title") or {}).get("rendered", ""))
        if SKIP_TITLE.search(title):
            continue
        l = Listing(source="kampmeyer", source_id=str(it["id"]), url=it["link"], title=title,
                    offer_type="makler")
        info = cache.get(l.id)
        if info is None:
            if fetched >= MAX_DETAIL_LOOKUPS:
                continue
            try:
                info = parse_detail(http.get(l.url).text)
            except Exception as e:
                log.warning("Kampmeyer-Detailseite %s: %s", l.url, e)
                continue
            cache.set(l.id, info)
            fetched += 1
        if not is_flat(info):
            continue
        apply_details(l, info)
        out.append(l)
    cache.save()
    log.info("kampmeyer: %d Detailseiten abgerufen", fetched)
    return out
