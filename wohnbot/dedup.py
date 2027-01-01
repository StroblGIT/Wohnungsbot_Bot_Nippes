"""Erkennt dieselbe Wohnung auf mehreren Quellen (unscharfer Vergleich)."""
from __future__ import annotations

import re

from .models import Listing

SQM_TOL = 1.5        # m²
PRICE_TOL = 0.03     # 3 %


def is_same_flat(a: Listing, b: Listing) -> bool:
    if a.source == b.source:
        # Gleiche Quelle: nur bei exakt gleichen Eckdaten (z. B. Sparkasse listet ein
        # Objekt doppelt). Neubauprojekte mit ähnlichen Einheiten bleiben getrennt.
        return (a.kind == b.kind and a.price is not None and a.price == b.price
                and a.sqm is not None and a.sqm == b.sqm and a.rooms == b.rooms)
    if a.kind != b.kind or a.kind == "":
        return False
    if a.sqm is None or b.sqm is None or abs(a.sqm - b.sqm) > SQM_TOL:
        return False
    if a.rooms is not None and b.rooms is not None and a.rooms != b.rooms:
        return False
    if a.price and b.price:
        if abs(a.price - b.price) / max(a.price, b.price) > PRICE_TOL:
            return False
    else:
        return False
    if a.postcode and b.postcode and a.postcode != b.postcode:
        return False
    return True


def _closeness(o: Listing, l: Listing) -> tuple:
    return (o.price != l.price, abs((o.price or 0) - (l.price or 0)), abs((o.sqm or 0) - (l.sqm or 0)))


def mark_duplicates(listings: dict[str, Listing]) -> int:
    """Setzt duplicate_of auf die zuerst gesehene Anzeige. Gibt Anzahl Duplikate zurück.

    Neubauprojekte haben viele ähnliche Wohnungen (z. B. 75 m² für 474.900 € und 479.900 €).
    Deshalb: Jede Anzeige nimmt pro Quelle höchstens ein Duplikat auf, und hat sie schon
    eines mit exakt gleichem Preis, zählen nur ähnliche Preise nicht mehr als dieselbe Wohnung.
    """
    active = sorted(
        (l for l in listings.values() if l.active),
        key=lambda l: (l.first_seen, l.id),
    )
    for l in listings.values():
        l.duplicate_of = ""
    originals: list[Listing] = []
    groups: dict[str, list[Listing]] = {}
    for lst in active:
        cands = [o for o in originals if is_same_flat(o, lst)]
        if not cands:
            originals.append(lst)
            continue
        best = min(cands, key=lambda o: _closeness(o, lst))
        lst.duplicate_of = best.id
        groups.setdefault(best.id, []).append(lst)

    for oid, dups in groups.items():
        orig = listings[oid]
        confirmed = any(d.price == orig.price for d in dups)
        taken: set[str] = set()
        for d in sorted(dups, key=lambda d: _closeness(orig, d)):
            if (confirmed and d.price != orig.price) or d.source in taken:
                d.duplicate_of = ""          # doch eine eigene Wohnung
            else:
                taken.add(d.source)

    for d in active:
        if d.duplicate_of:
            share_details(listings[d.duplicate_of], d)
    return sum(1 for l in active if l.duplicate_of)


SHARED_FLAGS = ("erbbaurecht", "vermietet", "provisionsfrei")
STREET = re.compile(r"[a-zäöüß]{3,}(straße|strasse|str\.|weg|platz|allee|gasse|ring|wall|ufer)\b", re.I)


def share_details(orig: Listing, dup: Listing) -> None:
    """Die sichtbare Anzeige übernimmt, was ein Duplikat genauer weiß (Adresse, Merkmale, Hinweise)."""
    for f in SHARED_FLAGS:
        if f in dup.flags and f not in orig.flags:
            orig.flags.append(f)
    if STREET.search(dup.address or "") and not STREET.search(orig.address or ""):
        orig.address = dup.address
    for attr, unknown_flag in (("outdoor_space", "aussenbereich_unbekannt"), ("elevator", "aufzug_unbekannt"),
                               ("parking", ""), ("year_built", ""), ("energy_class", "")):
        if getattr(orig, attr) in (None, "") and getattr(dup, attr) not in (None, ""):
            setattr(orig, attr, getattr(dup, attr))
            if unknown_flag in orig.flags:
                orig.flags.remove(unknown_flag)
