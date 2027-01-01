"""Vonovia (größter Wohnungskonzern, Miete und Verkauf) über die Suche von vonovia.de.

Die Suche auf vonovia.de lädt ihre Treffer aus /api/real-estate/list. Das dafür nötige
Token gibt /api/real-estate/search-token ohne Anmeldung und ohne Captcha aus (ttl 900 s);
es wird wie von der Website selbst als Header X-VON-Search-Token mitgeschickt.
robots.txt erlaubt /api/ (geprüft 2027-01-01). Das Impressum von Vonovia behält die
Vervielfältigung von Texten und Bildmaterial vor – daher werden nur Eckdaten übernommen
(keine Beschreibungstexte, keine Bilder), die Anzeige selbst bleibt per Link bei Vonovia.

Liste:  preis = Kaltmiete bzw. Kaufpreis. Bei Mieten steht der Stadtteil in "ort"
        ("Köln OT Nippes"), die Koordinaten sind dort Platzhalter. Bei Käufen steht in "ort"
        nur "Köln", dafür sind lat/lng echt -> grobe Lage über NIPPES_BBOX ("lage_geschaetzt").
        "anzahl_zimmer" ist manchmal falsch (Titel "2-Zimmer-Wohnung", Feld 1).
Exposé: statisches HTML mit Warmmiete, Zimmer, Geschoss, Baujahr, Ausstattung, Status.
"""
from __future__ import annotations

import logging
import re
from typing import Any

import requests
from bs4 import BeautifulSoup

from ..geo import in_nippes_bbox
from ..models import Listing
from .base import DetailCache, Http, enrich_from_details, parse_number, register

log = logging.getLogger("wohnbot")

BASE = "https://www.vonovia.de"
TOKEN_URL = BASE + "/api/real-estate/search-token"
LIST_URL = BASE + "/api/real-estate/list"
EXPOSE_URL = BASE + "/zuhause-finden/immobilien/{slug}"
PAGE_SIZE = 15            # Vorgabe der Website; größere Werte lehnt die API ab (HTTP 406)
MAX_PAGES = 12            # Köln: ~2 Seiten Miete, ~6 Seiten Kauf
MAX_DETAIL_LOOKUPS = 20   # pro Lauf; nur Anzeigen, die sonst alle Kriterien erfüllen

NUMBER_WORDS = {"ein": 1, "zwei": 2, "drei": 3, "vier": 4, "fünf": 5}
ROOMS_IN_TITLE = re.compile(
    r"(?<![\d,.])(\d(?:[,.]5)?)\s*-?\s*(?:zimmer|zi\b|zi\.|raum|räume)"
    r"|\b(ein|zwei|drei|vier|fünf)\s*-?\s*(?:zimmer|raum)", re.I)
OUTDOOR = ("balkon", "terrasse", "loggi", "garten")        # "loggi": Loggia und Loggien
NO_OUTDOOR = re.compile(r"\b(ohne|kein\w*)\s+(balkon|terrasse|loggi|garten)", re.I)
ELEVATOR = ("aufzug", "fahrstuhl", "lift")
NO_ELEVATOR = re.compile(r"\b(ohne|kein\w*)\s+(aufzug|fahrstuhl|lift)", re.I)
PARKING = ("stellplatz", "garage", "carport", "duplex")


class Blocked(PermissionError):
    pass


def _get(http: Http, url: str, **kw: Any) -> requests.Response:
    try:
        return http.get(url, **kw)
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else 0
        if code in (401, 403, 429):
            raise Blocked(f"vonovia.de sperrt den Zugriff (HTTP {code}) – wird nicht umgangen") from None
        raise


# --- Liste ----------------------------------------------------------------

def rooms_from_title(title: str) -> float | None:
    """'Moderne 2-Zimmer-Wohnung' -> 2, 'vermietete 3-Zi-ETW' -> 3, 'Dreizimmer ...' -> 3"""
    m = ROOMS_IN_TITLE.search(title or "")
    if not m:
        return None
    if m.group(1):
        return parse_number(m.group(1))
    return float(NUMBER_WORDS[m.group(2).lower()])


def district_from_ort(ort: str) -> str:
    """'Köln OT Nippes' -> 'Nippes', 'Köln' -> ''"""
    m = re.search(r"\bOT\s+(.+)$", ort or "")
    return m.group(1).strip() if m else ""


def parse_list(data: dict[str, Any], kind: str) -> list[Listing]:
    """Eine Antwort von /api/real-estate/list -> Listings (nur Köln)."""
    out = []
    for it in data.get("results") or []:
        ort = str(it.get("ort") or "")
        if not ort.startswith("Köln"):
            continue
        if str(it.get("vermarktungsart_kauf")) == "1":
            kind_ = "kauf"
        elif str(it.get("vermarktungsart_miete")) == "1":
            kind_ = "miete"
        else:
            kind_ = kind
        title = " ".join(str(it.get("titel") or "").split())
        rooms = float(it["anzahl_zimmer"]) if it.get("anzahl_zimmer") else None
        t_rooms = rooms_from_title(title)
        if t_rooms is not None and t_rooms != rooms:
            rooms = t_rooms               # Feld ist manchmal falsch; das Exposé korrigiert später
        district = district_from_ort(ort)
        flags = []
        if not district:
            try:
                lat, lng = float(it.get("lat") or 0), float(it.get("lng") or 0)
            except (TypeError, ValueError):
                lat = lng = 0.0
            if in_nippes_bbox(lat, lng):
                district = "Nippes"
                flags.append("lage_geschaetzt")
            elif 50.8 < lat < 51.1 and 6.7 < lng < 7.2 and str(it.get("plz") or "") != "50733":
                # echte Koordinaten außerhalb von Nippes (z. B. 50735/50739 in Niehl, Weidenpesch):
                # Stadtteil setzen, damit der Filter sie verwirft. Darf "Nippes" NICHT enthalten.
                district = "außerhalb (laut Koordinaten)"
        plz = str(it.get("plz") or "")
        street = str(it.get("strasse") or "").strip()
        price = it.get("preis")
        sqm = it.get("groesse")
        out.append(Listing(
            source="vonovia",
            source_id=str(it["wrk_id"]),
            url=EXPOSE_URL.format(slug=it["slug"]),
            title=title,
            kind=kind_,
            price=float(price) if price else None,
            price_type="kauf" if kind_ == "kauf" else "kalt",
            rooms=rooms,
            sqm=float(sqm) if sqm else None,
            address=", ".join(x for x in (street, f"{plz} {ort}".strip()) if x),
            postcode=plz,
            district=district,
            offer_type="wohnungsunternehmen",
            flags=flags,
        ))
    return out


# --- Exposé ---------------------------------------------------------------

def parse_floor(text: str) -> int | None:
    """'Erdgeschoss' / 'EG' -> 0, '2. OG' / '2. Obergeschoss' -> 2, 'Dachgeschoß' -> None"""
    t = (text or "").lower()
    m = re.search(r"(\d+)\s*\.?\s*(og\b|obergescho|etage|stock)", t)
    if m:
        return int(m.group(1))
    if re.search(r"erdgescho|\beg\b|hochparterre", t):
        return 0
    return None


def detail_fields(html_text: str) -> tuple[dict[str, str], list[str]]:
    """Alle Bezeichnung/Wert-Paare des Exposés und die Ausstattungs-Schlagworte."""
    soup = BeautifulSoup(html_text, "lxml")
    pairs: dict[str, str] = {}
    # Kennzahl-Kacheln oben ("1.362,56 €" / "Warmmiete", "2" / "Zimmer")
    for card in soup.select(".number .headlines"):
        head, sub = card.select_one(".headline"), card.select_one(".subline")
        if head and sub:
            pairs.setdefault(sub.get_text(" ", strip=True), head.get_text(" ", strip=True))
    # Tabellen "Überblick", "Kosten", "Details": <li><div class=name>…</div><div class=description>…
    for li in soup.select("li"):
        name, value = li.find("div", class_="name"), li.find("div", class_="description")
        if name and value:
            pairs[name.get_text(" ", strip=True)] = value.get_text(" ", strip=True)
    # Ausstattung: mal als Schlagwort-Badges, mal als <p>-Zeilen im Block "Ausstattung"
    badges = [b.get_text(" ", strip=True) for b in soup.select(".equipment-list .badge")]
    if not badges:
        for h in soup.find_all(["h2", "h3"]):
            if h.get_text(strip=True) == "Ausstattung":
                box = h.find_parent(class_="content")
                rte = box.find(class_="rte") if box else None
                if rte:
                    badges = [x.get_text(" ", strip=True) for x in rte.find_all(["p", "li"])]
                break
    return pairs, [b for b in badges if b]


def parse_detail(html_text: str) -> dict[str, Any]:
    pairs, badges = detail_fields(html_text)
    if not pairs:
        return {}
    info: dict[str, Any] = {}
    warm = pairs.get("Warmmiete") or pairs.get("Gesamtmiete")
    if warm and parse_number(warm):
        info["price"] = parse_number(warm)
        info["price_type"] = "warm"
    if pairs.get("Zimmer"):
        info["rooms"] = parse_number(pairs["Zimmer"])
    sqm = parse_number(pairs.get("Wohnfläche") or pairs.get("Größe"))
    if sqm:
        info["sqm"] = sqm
    floor = None
    for key in ("Geschoss", "Etage", "Art", "Objektart"):
        if pairs.get(key):
            floor = parse_floor(pairs[key])
            if floor is not None:
                break
    if floor is not None:
        info["floor"] = floor
    year = parse_number(pairs.get("Baujahr"))
    if year and 1800 <= year <= 2100:
        info["year_built"] = int(year)
    ec = (pairs.get("Energieeffizienzklasse") or "").strip().upper()
    if re.fullmatch(r"[A-H]\+{0,2}", ec):
        info["energy_class"] = ec
    low = [b.lower() for b in badges]
    if any(NO_OUTDOOR.search(b) for b in low):
        info["outdoor_space"] = False
    elif any(w in b for b in low for w in OUTDOOR):
        info["outdoor_space"] = True
    if any(NO_ELEVATOR.search(b) for b in low):
        info["elevator"] = False
    elif any(w in b for b in low for w in ELEVATOR):
        info["elevator"] = True
    if any(w in b for b in low for w in PARKING):
        info["parking"] = True
    status = (pairs.get("Status") or "").lower()
    if status:
        # "_"-Felder übernimmt apply_details nicht; daraus wird unten die Markierung
        info["_vermietet"] = "vermietet" in status and "unvermietet" not in status
    return info


def apply_status_flags(listings: list[Listing]) -> None:
    """Kaufwohnungen, deren Exposé 'Status: Vermietet' nennt, bekommen die Markierung 'vermietet'."""
    cache = DetailCache()
    for l in listings:
        info = cache.get(l.id) or {}
        if l.kind == "kauf" and info.get("_vermietet") and "vermietet" not in l.flags:
            l.flags.append("vermietet")


# --- Abruf ----------------------------------------------------------------

def fetch_kind(http: Http, token: str, kind: str) -> list[Listing]:
    out: list[Listing] = []
    seen: set[str] = set()
    for page in range(MAX_PAGES):
        params = {"rentType": kind, "immoType": "wohnung", "city": "Köln", "perimeter": 0,
                  "limit": PAGE_SIZE, "offset": page * PAGE_SIZE}
        data = _get(http, LIST_URL, params=params, headers={"X-VON-Search-Token": token}).json()
        fresh = [l for l in parse_list(data, kind) if l.source_id not in seen]
        seen.update(l.source_id for l in fresh)
        out.extend(fresh)
        count = int(((data.get("paging") or {}).get("info") or {}).get("count") or 0)
        if not data.get("results") or (page + 1) * PAGE_SIZE >= count:
            break
    return out


@register("vonovia")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    crit = cfg["criteria"]
    kinds = [k for k, on in (("miete", crit["rent"]["enabled"]), ("kauf", crit["buy"]["enabled"])) if on]
    token = _get(http, TOKEN_URL).json().get("token")
    if not token:
        raise ValueError("vonovia.de: kein Such-Token erhalten (Schnittstelle geändert?)")
    listings: list[Listing] = []
    for kind in kinds:
        listings.extend(fetch_kind(http, token, kind))
    # Exposé für alle Anzeigen, die sonst passen: Warmmiete, Zimmer, Balkon, Geschoss, Status
    n = enrich_from_details(listings, cfg, http, parse_detail, MAX_DETAIL_LOOKUPS, need=lambda l: True)
    apply_status_flags(listings)
    log.info("vonovia: %d Anzeigen, %d Exposés abgerufen", len(listings), n)
    return listings
