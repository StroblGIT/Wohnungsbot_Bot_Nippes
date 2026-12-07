"""Datenmodell für Wohnungsanzeigen."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any, Optional

STATUSES = ["neu", "angeschaut", "angefragt", "besichtigt", "abgelehnt"]


@dataclass
class Listing:
    source: str                     # z. B. "kleinanzeigen", "manual"
    source_id: str                  # ID der Anzeige bei der Quelle
    url: str
    title: str = ""
    kind: str = ""                  # "miete" | "kauf" | "versteigerung"
    price: Optional[float] = None   # Kaufpreis bzw. Miete (siehe price_type)
    price_type: str = ""            # "kauf" | "warm" | "kalt" | "verkehrswert"
    rooms: Optional[float] = None
    sqm: Optional[float] = None
    address: str = ""
    postcode: str = ""
    district: str = ""
    floor: Optional[int] = None
    year_built: Optional[int] = None
    energy_class: str = ""
    # Merkmale: True / False / None (unbekannt)
    outdoor_space: Optional[bool] = None
    elevator: Optional[bool] = None
    parking: Optional[bool] = None
    wbs_required: Optional[bool] = None
    offer_type: str = ""            # "makler" | "privat" | "genossenschaft" | "bank" | "versteigerung"
    description: str = ""
    image_url: str = ""

    # Vom System gepflegt
    first_seen: str = ""
    last_seen: str = ""
    active: bool = True
    duplicate_of: str = ""
    flags: list[str] = field(default_factory=list)   # z. B. "altbau", "balkon_unbekannt"

    @property
    def id(self) -> str:
        return f"{self.source}:{self.source_id}"

    @property
    def price_per_sqm(self) -> Optional[float]:
        if self.price and self.sqm:
            return round(self.price / self.sqm, 2)
        return None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["id"] = self.id
        d["price_per_sqm"] = self.price_per_sqm
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Listing":
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})
