"""JSON-Speicher: data/listings.json (Anzeigen) und data/runs.json (Lauf-Historie)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import DATA_DIR
from .models import Listing

LISTINGS_FILE = DATA_DIR / "listings.json"
RUNS_FILE = DATA_DIR / "runs.json"
MAX_RUNS = 90


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=False)
        f.write("\n")
    tmp.replace(path)


def load_listings(path: Path = LISTINGS_FILE) -> dict[str, Listing]:
    raw = _read_json(path, {"listings": []})
    return {d["id"]: Listing.from_dict(d) for d in raw.get("listings", [])}


def save_listings(listings: dict[str, Listing], path: Path = LISTINGS_FILE) -> None:
    ordered = sorted(listings.values(), key=lambda l: (l.first_seen, l.id), reverse=True)
    _write_json(path, {"updated": now_iso(), "listings": [l.to_dict() for l in ordered]})


def merge(
    existing: dict[str, Listing],
    fetched: list[Listing],
    source: str,
    ts: str,
) -> tuple[int, int]:
    """Übernimmt die Treffer einer erfolgreich gelaufenen Quelle.

    Gibt (neu, aktualisiert) zurück. Anzeigen der Quelle, die nicht mehr gefunden
    wurden, werden auf active=False gesetzt.
    """
    new = updated = 0
    seen: set[str] = set()
    for lst in fetched:
        seen.add(lst.id)
        old = existing.get(lst.id)
        if old is None:
            lst.first_seen = ts
            lst.last_seen = ts
            lst.active = True
            existing[lst.id] = lst
            new += 1
        else:
            lst.first_seen = old.first_seen or ts
            lst.last_seen = ts
            lst.active = True
            existing[lst.id] = lst
            updated += 1
    for lid, lst in existing.items():
        if lst.source == source and lid not in seen:
            lst.active = False
    return new, updated


def append_run(run: dict[str, Any], path: Path = RUNS_FILE) -> None:
    runs = _read_json(path, [])
    runs.append(run)
    _write_json(path, runs[-MAX_RUNS:])


def load_runs(path: Path = RUNS_FILE) -> list[dict[str, Any]]:
    return _read_json(path, [])
