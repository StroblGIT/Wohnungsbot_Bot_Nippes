"""Filtert Anzeigen nach den Kriterien aus config.yaml und setzt Markierungen."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .models import Listing

OUTDOOR_WORDS = ("balkon", "terrasse", "loggia", "loggien", "garten", "dachterrasse", "wintergarten")
ELEVATOR_WORDS = ("aufzug", "fahrstuhl", "personenaufzug", " lift")
PARKING_WORDS = ("stellplatz", "garage", "tiefgarage", "carport", "duplexparker")
WBS_REQUIRED = re.compile(r"\bwbs\b(?!\s*(nicht|kein))[^.]{0,30}(erforderlich|notwendig|benötigt|nötig|pflicht)|nur mit wbs|wohnberechtigungsschein (erforderlich|notwendig)", re.I)
WBS_NOT_REQUIRED = re.compile(r"(kein|ohne)\s+(wbs|wohnberechtigungsschein)|wbs\s+(nicht|kein)", re.I)
EFFICIENT_CLASSES = {"A+", "A", "B", "C"}
# Kaufwohnung ist vermietet (kein Einzug möglich), aber nicht "unvermietet"/"nicht vermietet"
# ("Kapitalanlage" allein reicht nicht: Neubauten werden oft auch so beworben.)
RENTED_OUT = re.compile(r"(?<!un)(?<!nicht )\bvermietete?[nrs]?\b(?!\s+werden)", re.I)
VACANT = re.compile(r"bezugsfrei|leerstehend|unvermietet|nicht vermietet|frei ab|frei werdend|eigennutzung", re.I)
LEASEHOLD = re.compile(r"erbbau|erbpacht", re.I)


@dataclass
class Verdict:
    keep: bool
    reasons: list[str] = field(default_factory=list)   # warum verworfen
    flags: list[str] = field(default_factory=list)     # Markierungen fürs Dashboard


def enrich_from_text(listing: Listing) -> Listing:
    """Leitet unbekannte Merkmale aus Titel und Beschreibung ab (setzt nur, was fehlt)."""
    text = f" {listing.title} {listing.description} ".lower()
    if listing.outdoor_space is None and any(w in text for w in OUTDOOR_WORDS):
        listing.outdoor_space = True
    if listing.elevator is None and any(w in text for w in ELEVATOR_WORDS):
        listing.elevator = True
    if listing.parking is None and any(w in text for w in PARKING_WORDS):
        listing.parking = True
    if listing.wbs_required is None:
        if WBS_NOT_REQUIRED.search(text):
            listing.wbs_required = False
        elif WBS_REQUIRED.search(text):
            listing.wbs_required = True
    if not listing.postcode:
        m = re.search(r"\b(5\d{4})\b", f"{listing.address} {listing.title}")
        if m:
            listing.postcode = m.group(1)
    if listing.kind == "kauf":
        if RENTED_OUT.search(text) and not VACANT.search(text) and "vermietet" not in listing.flags:
            listing.flags.append("vermietet")
        if LEASEHOLD.search(text) and "erbbaurecht" not in listing.flags:
            listing.flags.append("erbbaurecht")
    return listing


def _names_other_district(listing: Listing, crit: dict[str, Any]) -> str:
    """Nennt der Titel ausdrücklich einen anderen Stadtteil (z. B. '... in Köln-Mauenheim')?"""
    title = listing.title.lower()
    for d in crit.get("other_districts", []):
        if re.search(rf"\b{re.escape(d.lower())}\b", title):
            return d
    return ""


def estimated_warm_rent(listing: Listing, crit: dict[str, Any]) -> float | None:
    if listing.price is None:
        return None
    if listing.price_type == "kalt" and listing.sqm:
        return listing.price + listing.sqm * crit["rent"].get("nebenkosten_per_sqm", 3.5)
    return listing.price


def evaluate(listing: Listing, crit: dict[str, Any]) -> Verdict:
    v = Verdict(keep=True)

    def reject(reason: str) -> None:
        v.keep = False
        v.reasons.append(reason)

    # --- Lage ---
    loc_text = f"{listing.district} {listing.address} {listing.title}".lower()
    districts = [d.lower() for d in crit.get("districts", [])]
    if any(d in loc_text for d in districts):
        # "Köln-Nippes/Mauenheim": Nippes genannt, aber auch ein Nachbarviertel -> selbst prüfen
        if _names_other_district(listing, crit) or (
                listing.district and not any(d in listing.district.lower() for d in districts)):
            v.flags.append("lage_pruefen")
    elif listing.district:
        reject(f"Lage {listing.district}")
    elif _names_other_district(listing, crit):
        reject(f"Titel nennt {_names_other_district(listing, crit)}")
    elif listing.postcode in crit.get("postcodes_core", []):
        pass
    elif listing.postcode in crit.get("postcodes_partial", []):
        v.flags.append("lage_pruefen")
    elif listing.postcode:
        reject(f"PLZ {listing.postcode} außerhalb")
    elif crit.get("keep_unknown_location", False):
        v.flags.append("lage_unbekannt")
    else:
        reject("Lage unbekannt")

    # --- Größe ---
    if listing.rooms is None:
        v.flags.append("zimmer_unbekannt")
    elif not (crit["rooms_min"] <= listing.rooms <= crit["rooms_max"]):
        reject(f"{listing.rooms:g} Zimmer")

    if listing.sqm is None:
        v.flags.append("qm_unbekannt")
    elif listing.sqm < crit["sqm_min"]:
        reject(f"{listing.sqm:g} m²")

    # --- Preis / Art ---
    if listing.kind == "miete":
        if not crit["rent"]["enabled"]:
            reject("Miete deaktiviert")
        warm = estimated_warm_rent(listing, crit)
        if warm is None:
            v.flags.append("preis_unbekannt")
        elif warm > crit["rent"]["max_warm"]:
            reject(f"Warmmiete ~{warm:.0f} €")
        if listing.price_type == "kalt":
            v.flags.append("warmmiete_geschaetzt")
    elif listing.kind in ("kauf", "versteigerung"):
        if not crit["buy"]["enabled"]:
            reject("Kauf deaktiviert")
        if listing.kind == "versteigerung" and not crit["offer_types"].get("zwangsversteigerung", True):
            reject("Versteigerungen deaktiviert")
        if listing.price is None:
            v.flags.append("preis_unbekannt")
        elif listing.price > crit["buy"]["max_price"]:
            reject(f"Preis {listing.price:,.0f} €".replace(",", "."))
    else:
        v.flags.append("art_unbekannt")

    # --- Angebotsart ---
    ot = crit.get("offer_types", {})
    if listing.offer_type == "makler" and not ot.get("makler", True):
        reject("Maklerangebot")
    if listing.offer_type == "genossenschaft" and not ot.get("genossenschaft", True):
        reject("Genossenschaft")
    if ot.get("exclude_wbs") and listing.wbs_required:
        reject("WBS erforderlich")

    # --- Muss-Kriterien (unbekannt = behalten + markieren) ---
    must = crit.get("must", {})
    if must.get("outdoor_space"):
        if listing.outdoor_space is False:
            reject("kein Außenbereich")
        elif listing.outdoor_space is None:
            v.flags.append("aussenbereich_unbekannt")
    lift_floor = must.get("elevator_from_floor")
    if lift_floor is not None and listing.floor is not None and listing.floor >= lift_floor:
        if listing.elevator is False:
            reject(f"{listing.floor}. OG ohne Aufzug")
        elif listing.elevator is None:
            v.flags.append("aufzug_unbekannt")

    # --- Pluspunkte ---
    text = f"{listing.title} {listing.description}".lower()
    nice = crit.get("nice_to_have", [])
    if "altbau" in nice and ((listing.year_built and listing.year_built < 1950) or "altbau" in text):
        v.flags.append("altbau")
    if "neubau_oder_effizient" in nice and (
        (listing.year_built and listing.year_built >= 2000)
        or listing.energy_class.upper() in EFFICIENT_CLASSES
        or "neubau" in text
    ):
        v.flags.append("neubau_oder_effizient")
    if "stellplatz" in nice and listing.parking:
        v.flags.append("stellplatz")

    return v
