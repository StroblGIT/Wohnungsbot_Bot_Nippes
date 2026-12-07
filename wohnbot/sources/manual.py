"""Manuell erfasste Anzeigen aus data/manual.yaml (z. B. ImmoScout24-Links).

ImmoScout24 und Immowelt werden bewusst nicht automatisiert abgerufen
(Nutzungsbedingungen, Bot-Schutz). Links von dort trägt man hier ein,
per Hand oder über das Dashboard.
"""
from __future__ import annotations

import re
from typing import Any

import yaml

from ..config import DATA_DIR
from ..models import Listing
from .base import Http, register

MANUAL_FILE = DATA_DIR / "manual.yaml"


def source_id_from_url(url: str) -> str:
    m = re.search(r"immobilienscout24\.de/expose/(\d+)", url)
    if m:
        return f"is24-{m.group(1)}"
    m = re.search(r"immowelt\.de/expose/([\w-]+)", url)
    if m:
        return f"immowelt-{m.group(1)}"
    return re.sub(r"[^\w]+", "-", url.split("?")[0].split("://")[-1]).strip("-")[:80]


def clean_url(url: str) -> str:
    """Entfernt Tracking-Parameter aus Exposé-Links."""
    if "immobilienscout24.de/expose/" in url or "immowelt.de/expose/" in url:
        return url.split("?")[0]
    return url


def load_manual_entries() -> list[dict[str, Any]]:
    if not MANUAL_FILE.exists():
        return []
    with open(MANUAL_FILE, encoding="utf-8") as f:
        return yaml.safe_load(f) or []


@register("manual")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    out = []
    for e in load_manual_entries():
        url = clean_url(e["url"])
        out.append(Listing(
            source="manual",
            source_id=source_id_from_url(url),
            url=url,
            title=e.get("title", ""),
            kind=e.get("kind", ""),
            price=e.get("price"),
            price_type=e.get("price_type", "kauf" if e.get("kind") == "kauf" else "warm"),
            rooms=e.get("rooms"),
            sqm=e.get("sqm"),
            address=e.get("address", ""),
            postcode=str(e.get("postcode", "")),
            district=e.get("district", ""),
            floor=e.get("floor"),
            year_built=e.get("year_built"),
            outdoor_space=e.get("outdoor_space"),
            elevator=e.get("elevator"),
            parking=e.get("parking"),
            offer_type=e.get("offer_type", ""),
            description=e.get("notes", ""),
        ))
    return out
