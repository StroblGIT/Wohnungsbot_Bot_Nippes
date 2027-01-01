"""Änderungswächter für Seiten ohne einzelne Angebote.

Manche Anbieter listen keine einzelnen Wohnungen (Genossenschaften mit "aktuell keine
freien Wohnungen", Neubauprojekte mit Preisliste auf Anfrage). Für sie merkt sich der Bot
den Text eines Seitenbereichs und meldet, wenn er sich ändert.

Konfiguration in config.yaml unter `watch:`, Zustand in data/watch.json.
Der erste Abruf legt nur den Vergleichsstand an und meldet nichts.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from .config import DATA_DIR

log = logging.getLogger("wohnbot")

WATCH_FILE = DATA_DIR / "watch.json"
STRIP_TAGS = ["script", "style", "noscript", "nav", "header", "footer", "form", "iframe", "svg", "button"]
MAX_LINES = 400        # so viel Text wird pro Seite gespeichert
MAX_DIFF_LINES = 15    # so viele geänderte Zeilen kommen in Mail und Dashboard


def extract_lines(html: str, selector: str = "body") -> list[str]:
    """Sichtbarer Text des Bereichs `selector`, eine Zeile pro Textblock, ohne Dubletten in Folge."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(STRIP_TAGS):
        tag.decompose()
    root = soup.select_one(selector) or soup.body or soup
    lines: list[str] = []
    for raw in root.get_text("\n").split("\n"):
        line = " ".join(raw.replace("\xad", "").split())
        if line and (not lines or lines[-1] != line):
            lines.append(line)
    return lines[:MAX_LINES]


def digest(lines: list[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]


def diff(old: list[str], new: list[str]) -> tuple[list[str], list[str]]:
    """(hinzugekommene, weggefallene) Zeilen, in Seitenreihenfolge."""
    added, removed = [], []
    for op, a1, a2, b1, b2 in difflib.SequenceMatcher(a=old, b=new, autojunk=False).get_opcodes():
        if op in ("replace", "delete"):
            removed += old[a1:a2]
        if op in ("replace", "insert"):
            added += new[b1:b2]
    return added[:MAX_DIFF_LINES], removed[:MAX_DIFF_LINES]


def load_state(path: Path = WATCH_FILE) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(state: dict[str, dict[str, Any]], path: Path = WATCH_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def update(state: dict[str, dict[str, Any]], target: dict[str, Any], html: str, ts: str) -> dict[str, Any] | None:
    """Vergleicht eine abgerufene Seite mit dem gespeicherten Stand.

    Aktualisiert `state` und gibt bei einer Änderung eine Meldung zurück, sonst None.
    """
    name = target["name"]
    lines = extract_lines(html, target.get("selector", "body"))
    h = digest(lines)
    prev = state.get(name)
    entry = {
        "label": target.get("label", name),
        "url": target["url"],
        "hint": target.get("hint", ""),
        "hash": h,
        "lines": lines,
        "last_checked": ts,
        "last_changed": prev.get("last_changed", "") if prev else "",
        "added": prev.get("added", []) if prev else [],
        "removed": prev.get("removed", []) if prev else [],
        "ok": True,
        "error": "",
    }
    if prev is None or not prev.get("hash"):
        entry["since"] = ts                      # erster Stand: nur merken
        state[name] = entry
        return None
    entry["since"] = prev.get("since", ts)
    change = None
    if prev["hash"] != h:
        added, removed = diff(prev.get("lines", []), lines)
        entry.update(last_changed=ts, added=added, removed=removed)
        change = {"name": name, "label": entry["label"], "url": entry["url"], "hint": entry["hint"],
                  "added": added, "removed": removed}
    state[name] = entry
    return change


def run(cfg: dict[str, Any], http: Any, ts: str, state: dict[str, dict[str, Any]]) -> tuple[list[dict], dict]:
    """Prüft alle Seiten aus cfg['watch']. Gibt (Änderungen, Status für runs.json) zurück."""
    changes: list[dict] = []
    status: dict[str, Any] = {}
    for target in cfg.get("watch", []) or []:
        name = target["name"]
        try:
            html = http.get(target["url"]).text
        except Exception as e:  # eine kaputte Seite darf den Lauf nicht stoppen
            log.error("Wächter %s fehlgeschlagen: %s", name, e)
            entry = state.setdefault(name, {"label": target.get("label", name), "url": target["url"]})
            entry.update(ok=False, error=f"{type(e).__name__}: {e}"[:300], last_checked=ts)
            status[name] = {"ok": False, "error": entry["error"]}
            continue
        change = update(state, target, html, ts)
        status[name] = {"ok": True, "changed": change is not None}
        log.info("Wächter %-15s %s", name, "GEÄNDERT" if change else "unverändert")
        if change:
            changes.append(change)
    # Seiten, die nicht mehr in der Konfiguration stehen, vergessen
    for name in [n for n in state if n not in {t["name"] for t in cfg.get("watch", []) or []}]:
        del state[name]
    return changes, status
