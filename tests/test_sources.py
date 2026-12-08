"""Parser-Tests gegen gespeicherte Original-Seiten (tests/fixtures, Stand 2026-12-07).

Neue Fixtures holen: python tests/fetch_fixtures.py
"""
import json
from pathlib import Path

import pytest

from wohnbot.geo import in_nippes_bbox, split_koeln_location
from wohnbot.sources import (
    apartmentsb2b, citak, engelvoelkers, gag, kampmeyer, ksk, ohnemakler, onoffice, sparkasse, vonpoll,
    zeitwohnen, zvg,
)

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
    ("50737 Köln / Nippes", ("50737", "Nippes")),
    ("51105 Köln / Humboldt-Gremberg", ("51105", "Humboldt-Gremberg")),
    ("Köln / Esch/Auweiler", ("", "Esch/Auweiler")),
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


def test_ksk_detail_lage():
    assert ksk.parse_detail_location(read("ksk_detail_nippes.html")) == "50737 Köln / Nippes"
    assert ksk.parse_detail_location(read("ksk_detail_koeln.html")) == "51105 Köln"
    assert ksk.parse_detail_location("<html></html>") == ""


def test_ksk_enrich_nutzt_cache_und_fragt_nur_passende_ab(tmp_path, monkeypatch):
    from wohnbot.config import load_config
    from wohnbot.models import Listing
    from wohnbot.sources import base

    monkeypatch.setattr(base, "DATA_DIR", tmp_path)
    calls = []

    class FakeHttp:
        def get(self, url):
            calls.append(url)
            class R:
                text = read("ksk_detail_nippes.html")
            return R()

    def mk(sid, sqm):
        return Listing(source="ksk", source_id=sid, url=f"https://x/{sid}", kind="kauf", price=400000,
                       price_type="kauf", rooms=3, sqm=sqm, outdoor_space=True, address="Köln")

    cfg = load_config()
    ls = [mk("1", 80), mk("2", 40)]          # 2 ist zu klein -> keine Detailabfrage
    assert ksk.enrich_locations(ls, cfg, FakeHttp()) == 1
    assert ls[0].district == "Nippes" and ls[0].postcode == "50737"
    assert calls == ["https://x/1"]
    # zweiter Lauf: aus dem Cache, keine neue Anfrage
    ls2 = [mk("1", 80)]
    assert ksk.enrich_locations(ls2, cfg, FakeHttp()) == 0
    assert ls2[0].district == "Nippes" and len(calls) == 1


@pytest.mark.parametrize("fixture,name", [("roehricht.html", "roehricht"), ("cityhouse_kauf.html", "cityhouse")])
def test_onoffice(fixture, name):
    ls = onoffice.parse(read(fixture), name)
    assert_sane(ls)
    assert all(l.source == name and l.offer_type == "makler" for l in ls)
    assert all("detailseite" in l.url for l in ls)
    assert all(l.district or l.postcode for l in ls)


def test_kampmeyer_detail():
    info = kampmeyer.parse_detail(read("kampmeyer_detail.html"))
    assert info["postcode"] == "50733" and info["sqm"] == 38
    assert info["kind"] == "miete" and info["price_type"] == "warm" and info["price"] == 1285
    assert info["elevator"] is True
    assert kampmeyer.is_flat(info)
    assert not kampmeyer.is_flat({"_type": "Einfamilienhaus"})
    assert kampmeyer.SKIP_TITLE.search("Charmantes Einfamilienhaus mit Garten")
    assert not kampmeyer.SKIP_TITLE.search("Helle 3-Zimmer-Wohnung mit Balkon in Nippes")


def test_citak():
    ls = citak.parse(read("citak.html"))
    assert_sane(ls)
    assert all(l.kind == "kauf" and "/kaufen/wohnung/" in l.url for l in ls)   # keine verkauften/Häuser
    assert all(l.postcode for l in ls)


def test_apartmentsb2b():
    ls = apartmentsb2b.parse(read("apartmentsb2b.html"))
    assert_sane(ls, 5)
    assert any(l.district.startswith("Nippes") and l.postcode == "50733" for l in ls)
    assert all("moebliert_auf_zeit" in l.flags and l.price_type == "warm" for l in ls)


def test_zeitwohnen():
    ls = zeitwohnen.parse(read("zeitwohnen.html"))
    assert_sane(ls, 10)
    assert all(l.kind == "miete" and "moebliert_auf_zeit" in l.flags for l in ls)
    assert zeitwohnen.parse_detail(read("zeitwohnen_detail.html")) == {"postcode": "50674", "address": "50674 Köln"}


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
