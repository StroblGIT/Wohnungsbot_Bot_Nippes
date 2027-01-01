"""Makler mit onOffice-"Smartsite" (smartsite2.myonoffice.de/kunden/<kunde>/<nr>/immobilien.xhtml).

Erster Nutzer: Cakan Immobilien (Büro in Köln-Nippes, Christinastr. 64).

Ergebnisliste (9 Objekte je Seite), je Objekt div.object-object:
  p.hd a[href*="id[obj0]="]        -> Titel (oft gekürzt, endet auf " ...") und Exposé-Link
  p.sub                             -> Ort ("Köln", "Köln / Niehl", "Düsseldorf"), keine PLZ
  ul.data li > strong + span        -> "Kaufpreis" / "Mietpreis", "Fläche", "Zimmer"
  span.status-<x> auf dem Bild      -> reference / sold / rented (übersprungen), top / new
Blättern über ?p[obj0]=N (Links in .jumpbox). Seiten hinter der letzten zeigen wieder Seite 1.

Exposé ?id[obj0]=<ID>:
  h1                                -> voller Titel
  p.dimtext                         -> "Etagenwohnung, 74 m², 3 Zimmer in 50769 Köln"
  .datablock table tr: strong/span  -> Objektart, PLZ, Ort, Etage, Kaufpreis/Kaltmiete/Warmmiete ...
  .datablock.freetext               -> Objektbeschreibung, Ausstattung, Lagebeschreibung

Die Liste nennt weder PLZ noch Objektart. Deshalb wird für Anzeigen ohne PLZ, die sonst alle
Kriterien erfüllen, einmalig das Exposé gelesen (enrich_from_details, DetailCache); danach
fliegen Nicht-Wohnungen (Objektart laut Exposé) raus.

Einen weiteren Smartsite-Makler trägt man in BROKERS ein (Name -> Listen-URL) und den
Namen in config.yaml unter sources.
"""
from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import unquote, urljoin

import requests
from bs4 import BeautifulSoup

from ..geo import split_koeln_location
from ..models import Listing
from .base import DetailCache, Http, enrich_from_details, parse_number, register

log = logging.getLogger("wohnbot")

BROKERS: dict[str, dict[str, Any]] = {
    "cakan": {
        "label": "Cakan Immobilien",
        "base": "https://smartsite2.myonoffice.de/kunden/cakanimmobilien/15/immobilien.xhtml",
    },
}
MAX_PAGES = 12                 # Stand 2027-01: 76 Angebote = 9 Seiten
MAX_DETAIL_LOOKUPS = 30
DEFAULT_PAGE_PARAM = "p[obj0]"
# Status-Bänder, die "nicht mehr zu haben" bedeuten (CSS-Klasse status-<x> bzw. Bildname <x>_DEU.png)
SKIP_STATUS = ("reference", "sold", "rented", "referenz", "verkauft", "vermietet")
# Titel, die sicher keine Wohnung sind -> gar nicht erst aufnehmen (spart Exposé-Abrufe)
SKIP_TITLE = re.compile(
    r"\b(gewerbe\w*|(bau)?grundstück\w*|bauplätze?n?|mehrfamilienhaus|einfamilienhaus|zweifamilienhaus|"
    r"doppelhaushälfte|reihen\w*haus|bungalow|büro\w*|ladenlokal|praxis\w*|lagerhalle|"
    r"restaurant\w*|gastronomie\w*|gaststätte|hotel|kiosk|imbiss|"
    r"wohn- und geschäftshaus|zinshaus)\b", re.I)


def _text(el) -> str:
    return " ".join(el.get_text(" ", strip=True).split()) if el else ""


def clean_title(t: str) -> str:
    """'++Gepflegte 3-Zimmer-Wohnung mit Tiefgaragenstellp ...' -> 'Gepflegte ... Tiefgaragenstellp…'"""
    t = re.sub(r"^[\s+]+|[\s+]+$", "", " ".join((t or "").split()))
    if t.endswith("..."):
        t = t[:-3].rstrip(" +") + "…"
    return t


def _location(plz: str, ort: str) -> tuple[str, str, str]:
    """-> (address, postcode, district); fremde Orte landen als district (Filter verwirft)."""
    loc = f"{plz} {ort}".strip()
    postcode, district = split_koeln_location(loc)
    if not postcode:
        m = re.search(r"\b(\d{5})\b", plz)
        postcode = m.group(1) if m else ""
    if not district and ort and not ort.startswith("Köln"):
        district = ort
    return loc, postcode, district


def _status(obj) -> str:
    parts = []
    for el in obj.select('[class*="status-"]'):
        parts += [c for c in el.get("class", []) if c.startswith("status-")]
        m = re.search(r"/status/(\w+?)_", el.get("style", ""))
        if m:
            parts.append(m.group(1))
    return " ".join(parts).lower()


def page_param(html: str) -> str:
    """Name des Blätter-Parameters aus den Seitenlinks (Standard 'p[obj0]')."""
    m = re.search(r"[?&](p\[obj\d+\])=\d+", unquote(html))
    return m.group(1) if m else DEFAULT_PAGE_PARAM


def parse_page(html: str, source: str, base: str) -> tuple[list[Listing], set[str]]:
    """Ergebnisliste -> (aktive Wohnungs-Anzeigen, IDs ALLER Objekte der Seite)."""
    soup = BeautifulSoup(html, "lxml")
    out: list[Listing] = []
    keys: set[str] = set()
    for obj in soup.select(".object-object"):
        a = obj.select_one("p.hd a[href]") or obj.select_one('a[href*="id["]')
        if not a:
            continue
        href = a["href"]
        m = re.search(r"id\[obj\d+\]=(\d+)", unquote(href))
        if not m:
            continue
        sid = m.group(1)
        keys.add(sid)
        status = _status(obj)
        if any(s in status for s in SKIP_STATUS):
            continue                          # Referenz / verkauft / vermietet
        title = clean_title(_text(a))
        if SKIP_TITLE.search(title):
            continue
        data: dict[str, str] = {}
        for li in obj.select("ul.data li"):
            k = li.find("strong")
            v = k.find_next_sibling("span") if k else None
            if k and v:
                data[_text(k).rstrip(":").lower()] = _text(v)
        if "kaufpreis" in data:
            kind, price, ptype = "kauf", data["kaufpreis"], "kauf"
        elif "warmmiete" in data or "gesamtmiete" in data:
            kind, price, ptype = "miete", data.get("warmmiete") or data.get("gesamtmiete"), "warm"
        elif "mietpreis" in data or "kaltmiete" in data or "nettokaltmiete" in data:
            # "Mietpreis" ist in der Smartsite-Liste die Kaltmiete (das Exposé präzisiert ggf.)
            kind, price, ptype = "miete", data.get("mietpreis") or data.get("kaltmiete") or data.get("nettokaltmiete"), "kalt"
        else:
            kind, price, ptype = "", None, ""
        address, postcode, district = _location("", _text(obj.select_one("p.sub")))
        img = obj.select_one(".pic img[src]")
        out.append(Listing(
            source=source,
            source_id=sid,
            url=urljoin(base, href),
            title=title,
            kind=kind,
            price=parse_number(price),
            price_type=ptype,
            rooms=parse_number(data.get("zimmer") or data.get("anzahl zimmer")),
            sqm=parse_number(data.get("wohnfläche") or data.get("fläche")),
            address=address,
            postcode=postcode,
            district=district,
            offer_type="makler",
            image_url=img["src"] if img else "",
        ))
    return out, keys


def parse_list(html: str, source: str, base: str) -> list[Listing]:
    return parse_page(html, source, base)[0]


def _floor(text: str) -> int | None:
    t = text.lower()
    if re.search(r"\b(eg|erdgeschoss|hochparterre|parterre)\b", t):
        return 0
    n = parse_number(t)
    return int(n) if n is not None and n < 60 else None


_OUTDOOR = re.compile(r"\b(balkon\w*|terrasse\w*|dachterrasse\w*|loggia\w*|garten\w*|gartenanteil|wintergarten)\b", re.I)
_NO_OUTDOOR = re.compile(r"\b(kein|ohne)\w*\s+(balkon|terrasse|loggia|garten)", re.I)
_ELEVATOR = re.compile(r"\b(aufzug|fahrstuhl|personenaufzug|lift)\b", re.I)
_NO_ELEVATOR = re.compile(r"\b(kein|ohne)\w*\s+(aufzug|fahrstuhl|lift)", re.I)
_PARKING = re.compile(r"\b(\w*stellplatz\w*|\w*garage\w*|carport|duplexparker)\b", re.I)


def parse_detail(html_text: str) -> dict[str, Any]:
    """Exposé -> Felder für apply_details (plus '_type' = Objektart)."""
    soup = BeautifulSoup(html_text, "lxml")
    f: dict[str, str] = {}
    for tr in soup.select(".datablock table tr"):
        tds = tr.find_all("td")
        for i in range(0, len(tds) - 1, 2):
            k = _text(tds[i]).rstrip(":").lower()
            if k:
                f.setdefault(k, _text(tds[i + 1]))
    blocks: dict[str, str] = {}
    for b in soup.select(".datablock.freetext"):
        head = b.find("strong")
        if head:
            blocks[_text(head).lower()] = _text(b)[len(_text(head)):].strip()

    info: dict[str, Any] = {"_type": f.get("objektart", ""), "_subtype": f.get("objekttyp", "")}
    h1 = soup.find("h1")
    if h1:
        info["title"] = clean_title(_text(h1))

    dim = _text(soup.select_one("p.dimtext"))   # "Etagenwohnung, 74 m², 3 Zimmer in 50769 Köln"
    m_sqm = re.search(r"([\d.,]+)\s*m²", dim)
    m_rooms = re.search(r"([\d.,]+)\s*Zimmer", dim)
    m_loc = re.search(r"\bin\s+(.+)$", dim)

    plz, ort = f.get("plz", ""), f.get("ort", "")
    if not (plz or ort) and m_loc:
        ort = m_loc.group(1)
    if plz or ort:
        address, postcode, district = _location(plz, ort)
        street = " ".join(x for x in [f.get("straße") or f.get("strasse", ""), f.get("hausnummer", "")] if x)
        info.update(address=", ".join(x for x in [street, address] if x), postcode=postcode, district=district)

    info["sqm"] = parse_number(f.get("wohnfläche") or (m_sqm.group(1) if m_sqm else None))
    info["rooms"] = parse_number(f.get("anzahl zimmer") or f.get("zimmer") or (m_rooms.group(1) if m_rooms else None))

    if "kaufpreis" in f:
        info.update(kind="kauf", price=parse_number(f["kaufpreis"]), price_type="kauf")
    elif "warmmiete" in f or "gesamtmiete" in f:
        info.update(kind="miete", price=parse_number(f.get("warmmiete") or f.get("gesamtmiete")), price_type="warm")
    elif "kaltmiete" in f or "nettokaltmiete" in f or "mietpreis" in f:
        info.update(kind="miete", price=parse_number(f.get("kaltmiete") or f.get("nettokaltmiete") or f.get("mietpreis")),
                    price_type="kalt")
    elif f.get("vermarktungsart", "").lower() in ("kauf", "miete"):
        info["kind"] = f["vermarktungsart"].lower()

    if f.get("etage"):
        info["floor"] = _floor(f["etage"])
    baujahr = f.get("baujahr") or ""
    if not baujahr:
        m = re.search(r"Baujahr[^:]{0,25}:\s*(\d{4})", soup.get_text(" "))
        baujahr = m.group(1) if m else ""
    if parse_number(baujahr):
        info["year_built"] = int(parse_number(baujahr))
    ec = f.get("energieeffizienzklasse") or f.get("energieklasse") or ""
    if ec:
        info["energy_class"] = ec.split()[0].upper()

    about = f"{blocks.get('ausstattung', '')} {blocks.get('objektbeschreibung', '')}"
    if _NO_OUTDOOR.search(about):
        pass                                   # "kein Balkon": nichts behaupten
    elif _OUTDOOR.search(about) or any(k.startswith(("balkon", "terrasse")) for k in f):
        info["outdoor_space"] = True
    if "fahrstuhl" in f or "aufzug" in f:
        info["elevator"] = not (f.get("fahrstuhl") or f.get("aufzug", "")).lower().startswith("nein")
    elif _NO_ELEVATOR.search(about):
        info["elevator"] = False
    elif _ELEVATOR.search(about):
        info["elevator"] = True
    if _PARKING.search(about):
        info["parking"] = True
    desc = re.sub(r"^Objektnummer:\s*\S+\s*", "", blocks.get("objektbeschreibung", ""))
    if desc:
        info["description"] = desc[:1000]
    return {k: v for k, v in info.items() if v not in (None, "")}


def is_flat(info: dict[str, Any]) -> bool:
    """Objektart laut Exposé eine Wohnung? (unbekannt = ja)"""
    t = str(info.get("_type", "")).lower()
    return not t or "wohnung" in t


def fetch_broker(name: str, cfg: dict[str, Any], http: Http) -> list[Listing]:
    base = BROKERS[name]["base"]
    listings: list[Listing] = []
    seen: set[str] = set()
    param = DEFAULT_PAGE_PARAM
    for page in range(1, MAX_PAGES + 1):
        try:
            html = http.get(base if page == 1 else f"{base}?{param}={page}").text
        except requests.HTTPError as e:
            if page > 1 and e.response is not None and e.response.status_code == 404:
                break
            raise
        if page == 1:
            param = page_param(html)
        page_listings, keys = parse_page(html, name, base)
        new = keys - seen
        if not new:
            break                  # leer oder Wiederholung (hinter der letzten Seite kommt Seite 1)
        seen |= keys
        listings += [l for l in page_listings if l.source_id in new]
        if f"{param}={page + 1}" not in unquote(html):
            break                  # Seiten mit nur verkauften Objekten sind KEIN Ende der Liste

    cache = DetailCache()
    cache.prune(f"{name}:", {l.id for l in listings})
    cache.save()
    fetched = enrich_from_details(listings, cfg, http, parse_detail, max_lookups=MAX_DETAIL_LOOKUPS,
                                  need=lambda l: not l.postcode)
    cache = DetailCache()          # neu laden: enthält jetzt auch die eben gelesenen Exposés
    out = [l for l in listings if is_flat(cache.get(l.id) or {})]
    log.info("%s: %d Objekte, %d aktive Wohnungen, %d Exposés abgerufen", name, len(seen), len(out), fetched)
    return out


def _make(name: str):
    def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
        return fetch_broker(name, cfg, http)
    fetch.__name__ = f"fetch_{name}"
    return register(name)(fetch)


for _name in BROKERS:
    _make(_name)
