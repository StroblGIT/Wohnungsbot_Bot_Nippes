"""immobilien.de: bundesweites Portal, Köln-Listen für Kauf und Miete.

Die Seiten sind serverseitig gerendert (Next.js). Grunddaten kommen aus dem ld+json-Block
(schema.org ItemList: URL, Titel, PLZ, Fläche, Zimmer, Preis), ergänzt aus der Trefferkarte
(Straße/Stadtteil, Kalt-/Warmmiete, Etage, Baujahr, Anbieter). Eine eigene Nippes-URL gibt es
nicht (/kaufen/wohnung/koeln-nippes/ -> 404), daher die Köln-Liste mit ?page=N (24 je Seite).
robots.txt sperrt /api/ -> wird nicht benutzt. Cloudflare sperrt manche Rechenzentrums-IPs
(HTTP 403) -> klare Fehlermeldung, kein zweiter Versuch, keine Umgehung.

Lage: Nennt die Karte eine Straße, ist der Name dahinter der Stadtteil ("Josef-Bayer-Straße 8,
Nippes, 50733 Köln"). Ohne Straße steht dort oft nur der Stadtbezirk ("Lindenthal" für Sülz,
"Nippes" für eine Wohnung in Riehl) – dann zählt die Ortsangabe des Anbieters, und ein so
erkanntes "Nippes" außerhalb von 50733 bekommt die Markierung "lage_pruefen".
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import requests
from bs4 import BeautifulSoup, Tag

from ..geo import split_koeln_location
from ..models import Listing
from .base import Http, parse_number, register

log = logging.getLogger("wohnbot")

BASE = "https://www.immobilien.de"
LIST_URL = {"kauf": BASE + "/kaufen/wohnung/koeln/", "miete": BASE + "/mieten/wohnung/koeln/"}
PER_PAGE = 24
MAX_PAGES = 8
# Kölner Stadtbezirke: ohne Straße ist so ein Name keine verlässliche Stadtteil-Angabe
STADTBEZIRKE = {"innenstadt", "rodenkirchen", "lindenthal", "ehrenfeld", "nippes", "chorweiler",
                "porz", "kalk", "mülheim"}
CARD_LABELS = {"Fläche", "Zimmer", "Etage", "Baujahr"}
WARM_LABELS = ("warmmiete", "gesamtmiete", "inkl")


def _get(http: Http, url: str) -> str:
    try:
        text = http.get(url).text
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else 0
        if code in (403, 429):
            raise PermissionError(f"immobilien.de sperrt den Zugriff (HTTP {code}) – wird nicht umgangen") from None
        raise
    # Nur echte Prüfseiten; normale Seiten enthalten auch ein Cloudflare-Skript (challenge-platform/jsd)
    if "_cf_chl_opt" in text or "<title>Just a moment" in text or "<title>Attention Required" in text:
        raise PermissionError("immobilien.de zeigt eine Bot-Prüfung (Cloudflare) – wird nicht umgangen")
    return text


def parse_floor(text: str) -> int | None:
    """'EG' -> 0, '2. OG' -> 2, 'DG' -> None"""
    t = (text or "").strip().lower()
    m = re.match(r"(\d+)\s*\.?\s*(og|obergescho|etage|stock)", t)
    if m:
        return int(m.group(1))
    if t in ("eg", "hochparterre") or t.startswith("erdgescho"):
        return 0
    return None


def _item_list(soup: BeautifulSoup) -> dict[str, Any] | None:
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except ValueError:
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else data
        for node in nodes:
            if isinstance(node, dict) and node.get("@type") == "ItemList":
                return node
    return None


def parse_card(card: Tag) -> dict[str, Any]:
    """Zusatzangaben einer Trefferkarte (alles optional)."""
    info: dict[str, Any] = {}
    loc = card.find("span", title=True)
    if loc:
        parts = [s.get_text(" ", strip=True) for s in loc.find_all("span", recursive=False)]
        info["address"] = " ".join(loc["title"].split())
        rest = parts[-1] if parts else info["address"]
        info["street"] = parts[0] if len(parts) >= 2 else ""
        m = re.match(r"[\s,]*(.*?)[\s,]*\b5\d{4}\b", rest)
        info["area"] = m.group(1).strip(" ,") if m else ""
    for span in card.find_all("span"):
        text = span.get_text(" ", strip=True)
        if text in CARD_LABELS:
            holder = span.parent
            value = holder.find_next_sibling("span") if holder else None
            if value:
                info[text] = value.get_text(" ", strip=True)
        elif "price_label" not in info:
            prev = span.find_previous_sibling("span")   # <span>1.164 €</span><span>Kaltmiete</span>
            if prev is not None and prev.get_text(strip=True).endswith("€") and not text.endswith("€"):
                info["price_label"] = text
    alts = [i.get("alt", "") for i in card.find_all("img") if (i.get("alt") or "").startswith("Anbieter")]
    text = card.get_text(" ", strip=True)
    if "Von privat" in text or any("ohnemakler" in a.lower().replace(" ", "").replace("-", "") for a in alts):
        info["offer_type"] = "privat"        # OhneMakler = Angebote von Eigentümern
    elif alts:
        info["offer_type"] = "makler"
    return info


def parse(html: str, kind: str) -> tuple[list[Listing], int]:
    """Eine Ergebnisseite -> (Listings, Gesamtzahl laut Seite)."""
    soup = BeautifulSoup(html, "lxml")
    item_list = _item_list(soup)
    if item_list is None:
        raise ValueError("immobilien.de: ld+json-Trefferliste nicht gefunden (Seitenstruktur geändert?)")
    cards: dict[str, Tag] = {}
    for card in soup.select('[data-landing-area="card"]'):
        a = card.find("a", href=re.compile(r"/expose/\d+"))
        if a:
            cards[re.search(r"/expose/(\d+)", a["href"]).group(1)] = card
    out = []
    for el in item_list.get("itemListElement") or []:
        it = el.get("item") or {}
        url = it.get("url") or ""
        m = re.search(r"/expose/(\d+)", url)
        if not m:
            continue
        eid = m.group(1)
        addr = it.get("address") or {}
        locality = " ".join(str(addr.get("addressLocality") or "").split())
        if locality and not locality.startswith("Köln"):
            continue
        offers = it.get("offers") or {}
        func = str(offers.get("businessFunction") or "")
        kind_ = "kauf" if func.endswith("#Sell") else "miete" if func.endswith("#LeaseOut") else kind
        price = offers.get("price") or (offers.get("priceSpecification") or {}).get("price")
        card = parse_card(cards[eid]) if eid in cards else {}

        if kind_ == "kauf":
            price_type = "kauf"
        else:
            label = str(card.get("price_label", "")).lower()
            price_type = "warm" if any(w in label for w in WARM_LABELS) else "kalt"

        postcode = str(addr.get("postalCode") or "")
        flags: list[str] = []
        street, area = card.get("street", ""), card.get("area", "")
        if street:
            district = area                              # Stadtteil laut Portal
        else:
            district = split_koeln_location(locality)[1]  # Angabe des Anbieters, z. B. "Köln-Sülz"
            if not district and area.lower() not in STADTBEZIRKE:
                district = area
            if district.lower() == "nippes" and postcode != "50733":
                flags.append("lage_pruefen")             # evtl. nur Stadtbezirk Nippes
        sqm = (it.get("floorSize") or {}).get("value")
        rooms = it.get("numberOfRooms") or parse_number(card.get("Zimmer"))
        year = parse_number(card.get("Baujahr"))
        out.append(Listing(
            source="immobiliende",
            source_id=eid,
            url=f"{BASE}/expose/{eid}",
            title=" ".join(str(it.get("name") or "").split()),
            kind=kind_,
            price=parse_number(str(price)) if price else None,
            price_type=price_type,
            rooms=float(rooms) if rooms else None,
            sqm=float(sqm) if sqm else parse_number(card.get("Fläche")),
            address=card.get("address") or " ".join(x for x in (postcode, locality) if x),
            postcode=postcode,
            district=district,
            floor=parse_floor(card.get("Etage", "")),
            year_built=int(year) if year and 1800 <= year <= 2100 else None,
            offer_type=card.get("offer_type", ""),
            image_url=str(it.get("image") or ""),
            flags=flags,
        ))
    total = int(item_list.get("numberOfItems") or 0)
    return out, total


@register("immobiliende")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    crit = cfg["criteria"]
    kinds = [k for k, on in (("kauf", crit["buy"]["enabled"]), ("miete", crit["rent"]["enabled"])) if on]
    out: list[Listing] = []
    for kind in kinds:
        seen: set[str] = set()
        for page in range(1, MAX_PAGES + 1):
            url = LIST_URL[kind] + (f"?page={page}" if page > 1 else "")
            try:
                listings, total = parse(_get(http, url), kind)
            except requests.HTTPError as e:
                if page > 1 and e.response is not None and e.response.status_code == 404:
                    break
                raise
            fresh = [l for l in listings if l.source_id not in seen]
            seen.update(l.source_id for l in fresh)
            out.extend(fresh)
            if not fresh or page * PER_PAGE >= total:
                break
    log.info("immobiliende: %d Anzeigen", len(out))
    return out
