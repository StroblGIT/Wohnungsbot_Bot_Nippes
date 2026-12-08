"""CITAK Immobilien (Büro in Nippes, Yorckstraße): Kaufangebote in Köln."""
from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup

from ..geo import split_koeln_location
from ..models import Listing
from .base import Http, parse_number, register

URL = "https://citak-immobilien.de/immobilien-kaufen-in-koeln/"


def _text(el) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


def parse(html: str) -> list[Listing]:
    soup = BeautifulSoup(html, "lxml")
    out = []
    for card in soup.select("article.cmis-card--builtin"):
        link = card.select_one('a[href*="/immobilie/"]')
        if not link:
            continue
        href = link["href"]
        # /immobilie/<ort>/<kaufen|mieten|verkauft|vermietet>/<objektart>/<slug>/
        m = re.search(r"/immobilie/[^/]+/([^/]+)/([^/]+)/", href)
        status, objektart = (m.group(1), m.group(2)) if m else ("", "")
        kind = {"kaufen": "kauf", "mieten": "miete"}.get(status)
        if kind is None or objektart != "wohnung":
            continue                       # verkauft/vermietet oder kein Wohnungsangebot
        parts = [p.strip() for p in card.get_text("|", strip=True).split("|") if p.strip()]
        fields = {parts[i].rstrip(":").lower(): parts[i + 1] for i in range(len(parts) - 1)}
        loc = next((p for p in parts if re.match(r"5\d{4}\s", p)), "")
        title = next((p for p in parts if len(p) > 25 and "€" not in p), "")
        postcode, district = split_koeln_location(loc)
        m2 = re.search(r"Köln-([A-ZÄÖÜ][\wäöüß-]+)", title)
        if m2 and not district:
            district = m2.group(1)
        price = fields.get("kaufpreis") or fields.get("kaltmiete") or fields.get("warmmiete")
        out.append(Listing(
            source="citak",
            source_id=href.rstrip("/").rsplit("/", 1)[-1][:90],
            url=href,
            title=title,
            kind=kind,
            price=parse_number(price),
            price_type="kauf" if kind == "kauf" else ("warm" if "warmmiete" in fields else "kalt"),
            rooms=parse_number(fields.get("zimmer")),
            sqm=parse_number(fields.get("wohnfläche")),
            address=loc,
            postcode=postcode,
            district=district,
            offer_type="makler",
        ))
    return out


@register("citak")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    return parse(http.get(URL).text)
