"""Zwangsversteigerungen beim Amtsgericht Köln über zvg-portal.de.

Es wird nur die Ergebnisliste gelesen. Detailseiten (showZvg) und Anhänge sind laut
robots.txt gesperrt, deshalb verlinken wir sie nur.
"""
from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup

from ..geo import split_koeln_location
from ..models import Listing
from .base import Http, parse_number, register

BASE = "https://www.zvg-portal.de/"
SEARCH_URL = BASE + "index.php?button=Suchen&all=1"
FORM = {
    "ger_name": "Köln", "order_by": "2", "land_abk": "nw", "ger_id": "R3306",
    "az1": "", "az2": "", "az3": "", "az4": "", "art": "", "obj": "", "str": "",
    "hnr": "", "plz": "", "ort": "", "ortsteil": "", "vtermin": "", "btermin": "",
}


# Zeichen, auf die cp1252 die Bytes 0x80–0x9F abbildet (für die Reparatur doppelter Kodierung)
CP1252_HIGH = "".join(bytes([b]).decode("cp1252", errors="ignore") for b in range(0x80, 0xA0))


def _clean(text: str) -> str:
    return " ".join(text.split())


def parse(html: str) -> list[Listing]:
    if "Ã" in html:
        html = fix_encoding(html.encode("utf-8"))
    soup = BeautifulSoup(html, "lxml")
    out: list[Listing] = []
    # Jede Akte: Zeilen mit Label-Zelle ("Aktenzeichen", "Objekt/Lage", "Verkehrswert", "Termin")
    current: dict[str, Any] | None = None
    for tr in soup.find_all("tr"):
        tds = tr.find_all("td")
        if len(tds) < 2:
            continue
        label = _clean(tds[0].get_text(" ")).rstrip(":")
        value_td = tds[1]
        if label.startswith("Aktenzeichen"):
            if current:
                out.append(current)
            a = value_td.find("a", href=re.compile(r"showZvg"))
            current = {
                "az": _clean(value_td.get_text(" ")).split("(")[0].strip(),
                "url": BASE + a["href"].lstrip("/") if a else SEARCH_URL,
                "zvg_id": (re.search(r"zvg_id=(\d+)", a["href"]).group(1) if a else ""),
            }
        elif current is not None:
            if label.startswith("Objekt"):
                current["objekt"] = _clean(value_td.get_text(" "))
            elif label.startswith("Verkehrswert"):
                current["wert"] = _clean(value_td.get_text(" "))
            elif label.startswith("Termin"):
                current["termin"] = _clean(value_td.get_text(" "))
    if current:
        out.append(current)

    listings = []
    for c in out:
        objekt = c.get("objekt", "")
        if "wohnung" not in objekt.lower():
            continue
        postcode, district = split_koeln_location(objekt)
        # Das Portal nennt nur Klassen: "1 bis 2 Zimmer", "3 bis 4 Zimmer", "ab 5 Zimmer"
        rooms = None
        m = re.search(r"(\d+)\s*bis\s*(\d+)\s*Zimmer|ab\s*(\d+)\s*Zimmer|(\d+(?:,\d)?)\s*Zimmer", objekt)
        if m:
            rooms = parse_number(m.group(2) or m.group(3) or m.group(4))
        sqm = None
        m = re.search(r"(\d+(?:,\d+)?)\s*m²", objekt)
        if m:
            sqm = parse_number(m.group(1))
        listings.append(Listing(
            source="zvg",
            source_id=c.get("zvg_id") or re.sub(r"\W+", "-", c["az"]),
            url=c["url"],
            title=f"Zwangsversteigerung: {objekt[:120]}",
            kind="versteigerung",
            price=parse_number(c.get("wert")),
            price_type="verkehrswert",
            rooms=rooms,
            sqm=sqm,
            address=objekt[:200],
            postcode=postcode,
            district=district if district.lower() != "köln" else "",
            offer_type="versteigerung",
            description=f"Aktenzeichen {c['az']}. Termin: {c.get('termin', '?')}",
        ))
    return listings


def fetch_html(http: Http) -> str:
    r = http.post(SEARCH_URL, data={k: v.encode("utf-8") for k, v in FORM.items()})
    return fix_encoding(r.content)


def fix_encoding(raw: bytes) -> str:
    """Das Portal liefert je nach Lage cp1252 oder doppelt kodiertes UTF-8 ('KÃ¶ln')."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")
    if "Ã" in text or "Â" in text:
        def to_byte(ch: str) -> bytes:
            try:
                return ch.encode("cp1252")
            except UnicodeEncodeError:
                return ch.encode("latin-1")

        def repair(m: re.Match) -> str:
            try:
                return b"".join(to_byte(c) for c in m.group(0)).decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError):
                return m.group(0)
        text = re.sub(f"[Â-ô][\u0080-¿{CP1252_HIGH}]+", repair, text)
    return text


@register("zvg")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    return parse(fetch_html(http))
