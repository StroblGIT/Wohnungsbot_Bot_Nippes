"""Erkennt dieselbe Wohnung auf mehreren Quellen (unscharfer Vergleich)."""
from __future__ import annotations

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


def mark_duplicates(listings: dict[str, Listing]) -> int:
    """Setzt duplicate_of auf die zuerst gesehene Anzeige. Gibt Anzahl Duplikate zurück."""
    active = sorted(
        (l for l in listings.values() if l.active),
        key=lambda l: (l.first_seen, l.id),
    )
    for l in listings.values():
        l.duplicate_of = ""
    originals: list[Listing] = []
    dupes = 0
    for lst in active:
        match = next((o for o in originals if is_same_flat(o, lst)), None)
        if match:
            lst.duplicate_of = match.id
            dupes += 1
        else:
            originals.append(lst)
    return dupes
