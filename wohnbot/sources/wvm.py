"""WvM Gruppe (Bauträger, Köln und Berlin): Neubau-Eigentumswohnungen, provisionsfrei.

https://wvm.de/de/wohnungen ist statisches HTML (Ynfinite-CMS) und zeigt alle Einheiten
auf einer Seite (keine Blätterfunktion, Stand 2027-01-01, 142 Karten):
  div.item--units
    p.tagline.color-primary   -> "Köln - Nippes" | "Köln" | "Berlin - Karlshorst"
    p.tagline                 -> Straße + Hausnummer
    h3 a[href]                -> Titel + Detailseite /de/wohnungen/<slug>
    ul.list--inline li        -> "1. Etage", "3 Zimmer", "73,51 m²", "6.569 € / m²", "482.900 €"
    .energylabel              -> Energieeffizienzklasse
Einige Nippes-Karten (Niehler Kirchweg, Neusser Str. 367 b) nennen nur "Köln". PLZ,
Stadtteil, Etage, Balkon, Aufzug usw. stehen auf der Detailseite; die wird nur für
Einheiten abgerufen, die sonst alle Kriterien erfüllen (enrich_from_details + DetailCache).
WvM verkauft nur (Slugs "...-zum-kauf-..."); Mietangebote gibt es derzeit nicht, würden
aber an "miete" im Slug erkannt.
"""
from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..geo import split_koeln_location
from ..models import Listing
from .base import Http, enrich_from_details, parse_number, register

log = logging.getLogger("wohnbot")

BASE = "https://wvm.de"
URL = f"{BASE}/de/wohnungen"
MAX_DETAIL_LOOKUPS = 15
# Keine Wohnungen: Gewerbe ("...-ge-1-2-18"), Tiefgaragen-/Motorradstellplätze ("tg-stp", "msp")
SKIP_SLUG = re.compile(r"-(?:ge|stp|msp)-\d|tg-stp")
SKIP_TITLE = re.compile(r"^\W*(tiefgaragen-?|tg-?|motorrad-?)?stellplatz|\bgewerbe\b", re.I)
GONE = re.compile(r"\b(verkauft|reserviert|vergeben)\b", re.I)


def _text(el) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


def _location(tagline: str) -> tuple[str, str]:
    """'Köln - Nippes' -> ('Köln', 'Nippes'); 'Berlin - Karlshorst' -> ('Berlin', 'Karlshorst')."""
    city, _, part = tagline.partition(" - ")
    return city.strip(), part.strip()


def _provisionsfrei(soup: BeautifulSoup) -> bool:
    """True, wenn jede Projektkarte der Seite das Abzeichen "Provisionsfrei" trägt."""
    projects = soup.select("div.item--projects")
    return bool(projects) and all(
        any("provisionsfrei" in _text(b).lower() for b in p.select(".badge")) for p in projects)


def parse(html: str) -> list[Listing]:
    soup = BeautifulSoup(html, "lxml")
    no_fee = _provisionsfrei(soup)
    out: list[Listing] = []
    seen: set[str] = set()
    for card in soup.select("div.item--units"):
        link = card.select_one("h3 a[href]")
        if not link:
            continue
        href = link["href"]
        slug = href.rstrip("/").rsplit("/", 1)[-1]
        title = _text(link)
        button = _text(card.select_one(".item__footer a"))
        badges = " ".join(_text(b) for b in card.select(".badge"))
        if SKIP_SLUG.search(slug) or SKIP_TITLE.search(title) or "stellplatz" in button.lower():
            continue
        if GONE.search(badges) or GONE.match(title):
            continue
        # Stabiler Schlüssel: Typ-Präfix ("erdgeschosswohnung-", "etagenwohnung-") weglassen
        m = re.search(r"(in-[a-z]+-zu[mr]-[a-z]+-.+)$", slug)
        sid = m.group(1) if m else slug
        if sid in seen:
            continue
        seen.add(sid)

        tags = [_text(t) for t in card.select("p.tagline")]
        city, part = _location(tags[0] if tags else "")
        street = tags[1] if len(tags) > 1 else ""
        if city.lower() in ("köln", "koeln", "cologne"):
            district = part
            where = f"Köln-{part}" if part else "Köln"
        else:                                  # Berlin o. a. -> Filter verwirft
            district = f"{city}-{part}" if part else city
            where = district
        m = re.search(r"\b(\d{5})\b", street)
        postcode = m.group(1) if m else ""

        rooms = sqm = price = None
        floor: int | None = None
        for li in card.select("ul.list--inline li"):
            t = _text(li)
            if re.search(r"etage|\bog\b|geschoss", t, re.I):
                n = parse_number(t)
                floor = int(n) if n is not None else floor
            elif "zimmer" in t.lower():
                rooms = parse_number(t)
            elif "/" in t:                     # "6.569 € / m²" (Preis je m²)
                continue
            elif "m²" in t or "qm" in t.lower():
                sqm = parse_number(t)
            elif "€" in t:
                price = parse_number(t)
        if floor is None and (slug.startswith("erdgeschoss") or "erdgeschoss" in title.lower()):
            floor = 0

        kind = "miete" if re.search(r"zu[rm]-miete|mietwohnung", slug) else "kauf"
        img = card.select_one("figure img")
        title_l = title.lower()
        out.append(Listing(
            source="wvm",
            source_id=sid,
            url=urljoin(BASE, href),
            title=title,
            kind=kind,
            price=price,
            price_type="kauf" if kind == "kauf" else "kalt",
            rooms=rooms,
            sqm=sqm,
            address=", ".join(x for x in (street, where) if x),
            postcode=postcode,
            district=district,
            floor=floor,
            energy_class=_text(card.select_one(".energylabel")),
            outdoor_space=True if re.search(r"balkon|terrasse|loggia|garten", title_l) else None,
            offer_type="bautraeger",
            image_url=(img.get("src") or "") if img else "",
            flags=["provisionsfrei"] if no_fee and kind == "kauf" else [],
        ))
    return out


def _count(value: str) -> float:
    n = parse_number(value)
    return n if n is not None else (1.0 if value.strip().lower() in ("ja", "vorhanden") else 0.0)


def parse_detail(html: str) -> dict[str, Any]:
    """Angaben der Detailseite /de/wohnungen/<slug> (nur die eigene Einheit, nicht die
    Karten "Andere Wohnungen im Projekt")."""
    soup = BeautifulSoup(html, "lxml")
    info: dict[str, Any] = {}
    banner = soup.select_one("section.details--units-banner") or soup
    addr = _text(banner.select_one(".text--large"))
    facts: dict[str, str] = {}
    for li in soup.select("ul.list--facts li"):
        label, value = _text(li.select_one(".label")), _text(li.select_one(".value"))
        if label:
            facts.setdefault(label.lower(), value)
    ort = facts.get("ort", "")
    if addr:
        postcode, district = split_koeln_location(addr)
        info.update(address=addr, postcode=postcode, district=district)
    if ort:
        city, part = _location(ort)
        if part:
            info["district"] = part if city.lower() == "köln" else f"{city}-{part}"
    if "etage" in facts and parse_number(facts["etage"]) is not None:
        info["floor"] = int(parse_number(facts["etage"]))
    elif "erdgeschoss" in facts.get("etage", "").lower():
        info["floor"] = 0
    if "zimmer" in facts:
        info["rooms"] = parse_number(facts["zimmer"])
    if "wohnfläche" in facts:
        info["sqm"] = parse_number(facts["wohnfläche"])
    if "kaufpreis" in facts:
        info["price"] = parse_number(facts["kaufpreis"])
    if any(_count(v) > 0 for k, v in facts.items()
           if re.match(r"(balkon|terrass|loggi|garten|dachterrass)", k)):
        info["outdoor_space"] = True
    if any(re.search(r"stellpl|tiefgarage|garage|carport", k) for k in facts):
        info["parking"] = True
    year = facts.get("baujahr") or facts.get("energieausweis baujahr")
    if year and re.fullmatch(r"(19|20)\d\d", year.strip()):
        info["year_built"] = int(year)
    if facts.get("energieeffizienzklasse"):
        info["energy_class"] = facts["energieeffizienzklasse"]

    desc = ""
    for art in soup.select("div.newarticle"):
        if _text(art.select_one("h3")).lower() == "beschreibung":
            desc = _text(art.select_one(".text") or art)
            break
    if desc:
        info["description"] = desc[:2000]
        d = desc.lower()
        if re.search(r"\b(kein|keinen|ohne)\s+(aufzug|fahrstuhl|lift)", d):
            info["elevator"] = False
        elif re.search(r"aufzug|fahrstuhl|\blift\b", d):
            info["elevator"] = True
    return {k: v for k, v in info.items() if v not in (None, "")}


@register("wvm")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    listings = parse(http.get(URL).text)
    # Detailseiten für alle Einheiten, die sonst passen (Lage Nippes oder nur "Köln"):
    # liefert PLZ, Etage, Aufzug, Balkon, Baujahr. Berlin / andere Stadtteile fallen vorher raus.
    n = enrich_from_details(listings, cfg, http, parse_detail, max_lookups=MAX_DETAIL_LOOKUPS,
                            need=lambda l: True)
    log.info("wvm: %d Einheiten, %d Detailseiten abgerufen", len(listings), n)
    return listings
