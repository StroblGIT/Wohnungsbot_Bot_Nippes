"""Phönix Handelshaus: Neubauprojekt "Neues in Nippes", Knechtstedener Straße (Sechzigviertel).

Die Projektseite (Elementor) zeigt jede Wohnung in einem Kasten `.frostedglass` mit Titel
und den Paaren Preis / Wohnfläche / Zimmer. Die Wohnungen stehen nicht im onOffice-Feed
des Maklers (Quelle "phoenix") und haben keine eigenen Exposé-Seiten.
Vermutlich dasselbe Projekt wie neubau-nippes.de (Knechtstedener Str. 24–26).
"""
from __future__ import annotations

from typing import Any

from bs4 import BeautifulSoup

from ..models import Listing
from .base import Http, parse_number, register

URL = ("https://phoenix-handelshaus.de/immobilienangebote-koeln-phoenix-handelshaus/"
       "neubauwohnungen-koeln-nippes-phoenix-handelshaus/")
PROJECT = {
    "address": "Knechtstedener Straße 27, 50733 Köln",
    "postcode": "50733",
    "district": "Nippes",
    "year_built": 2028,        # bezugsfertig laut Seite 1.1.2028
}
LABELS = {"preis": "price", "wohnfläche": "sqm", "zimmer": "rooms"}
SOLD = ("verkauft", "reserviert", "vergeben")


def parse(html: str) -> list[Listing]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    for card in soup.select(".frostedglass"):
        texts = [" ".join(s.get_text(" ", strip=True).split()) for s in card.select(".elementor-heading-title")]
        texts = [t for t in texts if t]
        values: dict[str, str] = {}
        title = ""
        i = 0
        while i < len(texts):
            key = LABELS.get(texts[i].lower())
            if key and i + 1 < len(texts):
                values[key] = texts[i + 1]
                i += 2
                continue
            if not title:
                title = texts[i]
            i += 1
        price_txt = values.get("price", "")
        if not price_txt or "-" in price_txt or "–" in price_txt:
            continue                        # Projektübersicht mit Preisspanne, keine Wohnung
        if any(w in " ".join(texts).lower() for w in SOLD):
            continue
        rooms, sqm = parse_number(values.get("rooms")), parse_number(values.get("sqm"))
        if not title:
            title = f"Neues in Nippes: {rooms:g}-Zimmer-Neubauwohnung" if rooms else "Neues in Nippes: Neubauwohnung"
        low = title.lower()
        sid = card.get("data-id") or f"{sqm}-{parse_number(price_txt)}"
        out.append(Listing(
            source="phoenix_neubau",
            source_id=sid,
            url=f"{URL}#{sid}",
            title=title,
            kind="kauf",
            price=parse_number(price_txt),
            price_type="kauf",
            rooms=rooms,
            sqm=sqm,
            elevator=True,              # laut Projektbeschreibung: barrierefrei mit Aufzug
            outdoor_space=True if any(w in low for w in ("balkon", "terrasse", "loggia")) else None,
            offer_type="bautraeger",
            **PROJECT,
        ))
    return out


@register("phoenix_neubau")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    return parse(http.get(URL).text)
