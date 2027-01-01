"""CLOUDBERRY Real Estate (Neubauvertrieb Köln): Projektseiten mit Einheitenliste.

Die Seite https://cloudberry.de/projekte/<projekt>/immobilien füllt ihre Objektliste per
JavaScript aus einem Inline-Array:

    const allObjects = [
        { objektnummer: "5523-02", detailLink: "/projekte/objekte/...", name: "...",
          rooms: "2", livingSpace: "66", totalSpace: "0", floors: "", price: "399900",
          availability: "available" },   // "available" | "reserved" | "sold"
        ...
    ];

Das ist ein JS-Objektliteral (Schlüssel ohne Anführungszeichen), kein JSON. Es wird
zeichenweise (Strings beachtend) in Objekte zerlegt und je Objekt per Regex gelesen.
Die Liste nennt keine Adresse; Lage und Projektmerkmale stehen deshalb unten in PROJECTS.
Weitere Cloudberry-Projekte: Eintrag in PROJECTS ergänzen (nur solche in/um Nippes nötig).
"""
from __future__ import annotations

import html as htmllib
import json
import logging
import re
from typing import Any

from ..models import Listing
from .base import Http, register

log = logging.getLogger("wohnbot")

BASE = "https://cloudberry.de"
PROJECTS: dict[str, dict[str, Any]] = {
    "trio-am-nordpark": {
        "label": "TRIO am Nordpark",
        "url": f"{BASE}/projekte/trio-am-nordpark/immobilien",
        "address": "Kretzerstraße 9, 50733 Köln-Nippes",
        "postcode": "50733",
        "district": "Nippes",
        # Bezug ab Mai 2028 (die Detailseiten nennen "Baujahr 2026" = Baubeginn)
        "year_built": 2028,
        # 25 barrierearme Wohnungen auf einem Erbbaugrundstück (zzgl. Erbbauzins)
        "flags": ["erbbaurecht"],
    },
}
AVAILABLE = {"available", "verfuegbar", "verfügbar", "frei"}

_KV = re.compile(
    r"""([A-Za-z_$][\w$]*)\s*:\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'|(-?\d+(?:\.\d+)?|true|false|null))""")


def _scan_until_close(src: str, start: int, open_ch: str, close_ch: str) -> int:
    """Index der schließenden Klammer zu src[start-1] == open_ch (Strings werden übersprungen)."""
    depth, quote, esc = 1, "", False
    for i in range(start, len(src)):
        c = src[i]
        if quote:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == quote:
                quote = ""
        elif c in "\"'`":
            quote = c
        elif c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return i
    return -1


def _js_string(raw: str, quote: str) -> str:
    if quote == '"':
        try:
            return json.loads(f'"{raw}"')
        except ValueError:
            pass
    return raw.replace("\\" + quote, quote).replace("\\\\", "\\")


def extract_objects(html: str, var: str = "allObjects") -> list[dict[str, str]]:
    """Liest das JS-Array `var = [ {...}, ... ]` aus dem Seitenquelltext."""
    m = re.search(rf"\b{re.escape(var)}\s*=\s*\[", html)
    if not m:
        return []
    end = _scan_until_close(html, m.end(), "[", "]")
    if end < 0:
        return []
    src = html[m.end():end]
    try:                                  # falls die Seite einmal echtes JSON ausliefert
        data = json.loads(f"[{src}]")
        return [{k: "" if v is None else str(v) for k, v in d.items()} for d in data if isinstance(d, dict)]
    except ValueError:
        pass
    objs: list[dict[str, str]] = []
    i = 0
    while True:
        i = src.find("{", i)
        if i < 0:
            break
        j = _scan_until_close(src, i + 1, "{", "}")
        if j < 0:
            break
        body = src[i + 1:j]
        d: dict[str, str] = {}
        for kv in _KV.finditer(body):
            k, dq, sq, lit = kv.groups()
            if k in d:
                continue
            if dq is not None:
                d[k] = _js_string(dq, '"')
            elif sq is not None:
                d[k] = _js_string(sq, "'")
            else:
                d[k] = "" if lit == "null" else lit
        objs.append(d)
        i = j + 1
    return objs


def _num(v: str | None) -> float | None:
    """'399900' -> 399900.0, '95,39' -> 95.39, '' / '0' -> None."""
    if not v:
        return None
    s = str(v).strip().replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        n = float(s)
    except ValueError:
        return None
    return n if n > 0 else None


def parse(html: str, project: str = "trio-am-nordpark") -> list[Listing]:
    p = PROJECTS.get(project, {"label": project.replace("-", " ").title()})
    label = p["label"]
    out: list[Listing] = []
    seen: set[str] = set()
    for o in extract_objects(html):
        status = o.get("availability", "").strip().lower()
        if status not in AVAILABLE:
            continue                       # reserviert / verkauft / unbekannt
        link = o.get("detailLink", "").strip()
        sid = o.get("objektnummer", "").strip() or link.rstrip("/").rsplit("/", 1)[-1]
        if not sid or not link or sid in seen:
            continue
        seen.add(sid)
        rooms, sqm, price = _num(o.get("rooms")), _num(o.get("livingSpace")), _num(o.get("price"))
        name = " ".join(htmllib.unescape(o.get("name", "")).split())
        # "name" ist teils ein Werbehinweis ("*Silvesterbesichtigung am ...*") statt eines Titels
        notice = name.startswith("*") or not name
        title = (f"{label}: {rooms:g}-Zimmer-Wohnung, {sqm:g} m²" if rooms and sqm else label) if notice else name
        slug = link.rstrip("/").rsplit("/", 1)[-1]
        slug_text = slug.removeprefix(f"{project}-").replace("-", " ")   # Werbezeile der Einheit
        description = slug_text + (f" | {name.strip('* ')}" if notice and name else "")
        outdoor = True if re.search(r"balkon|terrasse|loggia|garten", slug_text + " " + name, re.I) else None
        out.append(Listing(
            source="cloudberry",
            source_id=sid,
            url=link if link.startswith("http") else BASE + "/" + link.lstrip("/"),
            title=title,
            kind="kauf",
            price=price,
            price_type="kauf",
            rooms=rooms,
            sqm=sqm,
            address=p.get("address", ""),
            postcode=p.get("postcode", ""),
            district=p.get("district", ""),
            year_built=p.get("year_built"),
            outdoor_space=outdoor,
            offer_type="bautraeger",
            description=description,
            flags=list(p.get("flags", [])),
        ))
    return out


@register("cloudberry")
def fetch(cfg: dict[str, Any], http: Http) -> list[Listing]:
    out: list[Listing] = []
    for key, p in PROJECTS.items():
        html = http.get(p["url"]).text
        ls = parse(html, key)
        if not ls and "allObjects" not in html:
            log.warning("cloudberry %s: Objektliste (allObjects) nicht gefunden", key)
        out.extend(ls)
    return out
