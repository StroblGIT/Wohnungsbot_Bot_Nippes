"""Grobe Lage-Helfer für Köln-Nippes."""
from __future__ import annotations

import re

# Näherungsweises Rechteck um den Stadtteil Nippes (nicht exakt!):
# Süd ~ Innere Kanalstraße, Nord ~ Gürtel, West ~ Bahnlinie (Bilderstöckchen),
# Ost ~ Amsterdamer Straße (Riehl). Treffer daraus bekommen die Markierung "lage_geschaetzt".
NIPPES_CENTER = (50.9606, 6.9545)
# Kalibriert am 2026-12-07 an echten Anzeigen: Süd 50.957 schließt das Agnesviertel aus,
# Nord 50.972 Mauenheim/Niehl, Ost 6.966 Riehl, West 6.940 Bilderstöckchen/Neuehrenfeld.
NIPPES_BBOX = (50.957, 6.940, 50.972, 6.966)  # lat_min, lng_min, lat_max, lng_max


def in_nippes_bbox(lat: float | None, lng: float | None) -> bool:
    if lat is None or lng is None:
        return False
    la0, lo0, la1, lo1 = NIPPES_BBOX
    return la0 <= lat <= la1 and lo0 <= lng <= lo1


def split_koeln_location(text: str) -> tuple[str, str]:
    """'51069 Köln / Dellbrück – Dellbrück' -> ('51069', 'Dellbrück')
    '50933 Köln (Braunsfeld)' -> ('50933', 'Braunsfeld'); 'Köln-Grengel' -> ('', 'Grengel')
    'Köln' -> ('', '')"""
    text = " ".join((text or "").split())
    m = re.search(r"\b(5\d{4})\b", text)
    postcode = m.group(1) if m else ""
    district = ""
    for pat in (r"Köln\s*/\s*(.+?)(?:\s+[–-]\s+|\s*[(,|]|$)", r"Köln\s*\(([^)]+)\)", r"Köln,\s*([A-ZÄÖÜ][\wäöüß./-]+)",
                r"Köln\s+[–-]\s+([A-ZÄÖÜ][^–(|]+)", r"Köln-([A-ZÄÖÜ][\w./ -]+)",
                r"Köln\s+([A-ZÄÖÜ][\wäöüß./-]+)$"):
        m = re.search(pat, text)
        if m:
            district = m.group(1).strip(" -–")
            break
    return postcode, district
