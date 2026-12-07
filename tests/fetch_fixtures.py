"""Lädt je eine echte Seite pro Quelle nach tests/fixtures/ (für Parser-Tests).

python tests/fetch_fixtures.py [quelle ...]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wohnbot.config import load_config  # noqa: E402
from wohnbot.sources.base import Http  # noqa: E402

FIX = Path(__file__).parent / "fixtures"

TARGETS = {
    "ksk.json": ("GET", "https://www.ksk-immobilien.de/wp-json/wp/v2/estate?per_page=100&page=1"),
    "sparkasse_kauf.html": ("GET", "https://immobilien.sparkasse.de/immobilien/treffer?estateTypeGroupingId=403&marketingType=buy&maxPrice=700000&perimeter=2&sortBy=date_desc&usageType=residential&zipCityEstateId=50.9606%2F6.9545%2F0__K%C3%B6ln-Nippes&page=1"),
    "engelvoelkers.html": ("GET", "https://www.engelvoelkers.com/de/de/immobilien/res/kaufen/wohnung/nordrhein-westfalen/koeln/nippes"),
    "vonpoll_kauf.html": ("GET", "https://www.von-poll.com/de/wohnung-kaufen/koeln"),
    "ohnemakler_kauf.html": ("GET", "https://www.ohne-makler.net/immobilien/wohnung-kaufen/nordrhein-westfalen/koln/"),
    "gag.html": ("GET", "https://www.gag-koeln.de/immobiliensuche/wohnung-mieten"),
}


def main(names: list[str]) -> None:
    FIX.mkdir(exist_ok=True)
    http = Http(load_config())
    for fname, (method, url) in TARGETS.items():
        if names and fname.split(".")[0] not in names and fname not in names:
            continue
        try:
            r = http.get(url)
            (FIX / fname).write_bytes(r.content)
            print(f"ok   {fname:28} {len(r.content):>8} B")
        except Exception as e:
            print(f"FAIL {fname:28} {e}")


if __name__ == "__main__":
    main(sys.argv[1:])
