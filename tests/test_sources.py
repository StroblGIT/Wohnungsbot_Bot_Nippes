"""Parser-Tests gegen gespeicherte Original-Seiten (tests/fixtures, Stand 2026-12-07).

Neue Fixtures holen: python tests/fetch_fixtures.py
"""
import json
from pathlib import Path

import pytest

from wohnbot.geo import in_nippes_bbox, split_koeln_location
from wohnbot.sources import engelvoelkers, gag, ksk, ohnemakler, sparkasse, vonpoll, zvg

F = Path(__file__).parent / "fixtures"


def read(name: str) -> str:
    return (F / name).read_text(encoding="utf-8")


def assert_sane(listings, min_count=1, need=("price", "rooms", "sqm", "title", "url")):
    assert len(listings) >= min_count
    ids = [l.id for l in listings]
    assert len(ids) == len(set(ids)), "doppelte IDs innerhalb einer Quelle"
    for field in need:
        filled = sum(getattr(l, field) not in (None, "") for l in listings)
        assert filled >= 0.8 * len(listings), f"{field} fehlt zu oft"
    for l in listings:
        assert l.url.startswith("https://")
        assert l.kind in ("miete", "kauf", "versteigerung")
        if l.sqm is not None:
            assert 10 < l.sqm < 1000, l.sqm


@pytest.mark.parametrize("text,expected", [
    ("51069 Köln / Dellbrück – Dellbrück", ("51069", "Dellbrück")),
    ("50933 Köln (Braunsfeld)", ("50933", "Braunsfeld")),
    ("51063 Köln – Mülheim", ("51063", "Mülheim")),
    ("Eigentumswohnung : Etzelstraße 231, 50739 Köln, Longerich", ("50739", "Longerich")),
    ("Köln / Nippes", ("", "Nippes")),
    ("Köln-Grengel", ("", "Grengel")),
    ("Köln", ("", "")),
])
def test_split_koeln_location(text, expected):
    assert split_koeln_location(text) == expected


def test_bbox():
    assert in_nippes_bbox(50.9627, 6.9524)       # Wilhelmplatz
    assert not in_nippes_bbox(50.9375, 6.9603)   # Dom
    assert not in_nippes_bbox(50.9550, 6.9601)   # Agnesviertel (echte Anzeige)
    assert not in_nippes_bbox(50.9735, 6.9416)   # Mauenheim (echte Anzeige)
    assert not in_nippes_bbox(50.9606, 6.9820)   # Colonia-Hochhaus Riehl
    assert not in_nippes_bbox(None, None)


def test_ksk():
    ls = ksk.parse(json.loads(read("ksk.json")))
    assert_sane(ls)
    assert all(l.address.startswith("Köln") for l in ls)


def test_sparkasse():
    ls, total = sparkasse.parse(read("sparkasse_kauf.html"))
    assert_sane(ls, 10)
    assert total >= len(ls)
    nippes = [l for l in ls if l.district == "Nippes"]
    assert nippes and all(l.kind == "kauf" for l in ls)


def test_engelvoelkers():
    ls, total = engelvoelkers.parse(read("engelvoelkers.html"))
    assert_sane(ls, 5)
    assert total >= len(ls)
    assert sum(bool(l.district) for l in ls) >= 0.8 * len(ls)


def test_vonpoll():
    ls = vonpoll.parse(read("vonpoll_kauf.html"), "kauf")
    assert_sane(ls, 10)
    assert all(l.postcode for l in ls)


def test_ohnemakler():
    ls = ohnemakler.parse(read("ohnemakler_kauf.html"), "kauf")
    assert_sane(ls, 10)
    assert all(l.offer_type == "privat" for l in ls)


def test_gag():
    ls = gag.parse(read("gag.html"))
    assert_sane(ls)
    assert ls[0].price_type == "warm"


def test_zvg():
    ls = zvg.parse(read("zvg.html"))
    assert_sane(ls, need=("price", "rooms", "title", "url"))
    assert all(l.kind == "versteigerung" and "zvg_id=" in l.url for l in ls)
    assert all("Ã" not in l.address for l in ls), "Kodierung nicht repariert"
    assert zvg.fix_encoding("Krà ¶ver".encode()) == "Krà ¶ver"  # harmlose Texte bleiben
    assert zvg.fix_encoding("StraÃŸe".encode()) == "Straße"
