"""Parser-Tests für Bauträger-/Neubauquellen: WvM Gruppe und Cloudberry (TRIO am Nordpark).

Fixtures (Stand 2027-01-01, mit dem Http-Client des Bots geladen):
  wvm.html             https://wvm.de/de/wohnungen
  wvm_detail.html      https://wvm.de/de/wohnungen/in-koeln-zum-kauf-neusser-strasse-367-we-85
  cloudberry_trio.html https://cloudberry.de/projekte/trio-am-nordpark/immobilien
"""
from pathlib import Path

import pytest

from wohnbot.config import load_config
from wohnbot.filter import enrich_from_text, evaluate
from wohnbot.sources import cloudberry, wvm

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


@pytest.fixture(scope="module")
def crit():
    return load_config()["criteria"]


def kept(listings, crit):
    out = []
    for l in listings:
        enrich_from_text(l)
        if evaluate(l, crit).keep:
            out.append(l)
    return out


# --- WvM ------------------------------------------------------------------

@pytest.fixture(scope="module")
def wvm_list():
    return wvm.parse(read("wvm.html"))


def by_id(listings, suffix):
    hits = [l for l in listings if l.source_id.endswith(suffix)]
    assert len(hits) == 1, suffix
    return hits[0]


def test_wvm_parse(wvm_list):
    assert_sane(wvm_list, 100)
    assert all(l.source == "wvm" and l.kind == "kauf" and l.price_type == "kauf" for l in wvm_list)
    assert all(l.offer_type == "bautraeger" and "provisionsfrei" in l.flags for l in wvm_list)
    assert all(l.url.startswith("https://wvm.de/de/wohnungen/") for l in wvm_list)
    # keine Stellplätze / Gewerbeeinheiten
    assert not any("-ge-" in l.source_id or "stp" in l.source_id or "msp" in l.source_id for l in wvm_list)
    assert not any("stellplatz" in l.title.lower() or "gewerbe" in l.title.lower() for l in wvm_list)
    # Typ-Präfix ist nicht Teil der ID
    assert all(l.source_id.startswith("in-") for l in wvm_list)


def test_wvm_nippes_einheiten(wvm_list):
    nippes = [l for l in wvm_list if l.district == "Nippes"]
    assert len(nippes) == 8
    assert all(l.address.endswith("Köln-Nippes") and "Neusser Straße 367" in l.address for l in nippes)
    u = by_id(wvm_list, "neusser-strasse-367-we-19")
    assert (u.price, u.sqm, u.rooms) == (482900, 73.51, 3)
    assert u.energy_class == "A+" and u.outdoor_space is True
    assert u.address == "Neusser Straße 367 a, Köln-Nippes"
    u = by_id(wvm_list, "neusser-strasse-367-we-01")
    assert (u.price, u.sqm, u.rooms, u.floor) == (549900, 81.52, 3, 0)
    # Karten ohne Stadtteil (nur "Köln"): Lage kommt erst von der Detailseite
    for sid in ("we-85", "we-78", "we-29"):
        u = by_id(wvm_list, f"neusser-strasse-367-{sid}")
        assert u.district == "" and u.postcode == "" and u.address.endswith(", Köln")
    assert by_id(wvm_list, "neusser-strasse-367-we-85").floor == 4


def test_wvm_andere_orte_werden_verworfen(wvm_list, crit):
    berlin = [l for l in wvm_list if l.district.startswith("Berlin")]
    assert len(berlin) > 50
    assert all(not evaluate(l, crit).keep for l in berlin)
    assert by_id(wvm_list, "niehler-str-we-1-1-07").district == "Niehl"
    assert by_id(wvm_list, "rhoendorfer-strasse-4-we-73").district == "Sülz & Klettenberg"
    ids = {l.source_id.rsplit("-zum-kauf-", 1)[-1] for l in kept(wvm.parse(read("wvm.html")), crit)}
    assert ids == {"neusser-strasse-367-we-19", "neusser-strasse-367-we-01"}


def test_wvm_detail():
    info = wvm.parse_detail(read("wvm_detail.html"))
    assert info["address"] == "Niehler Kirchweg 34, 50733 Köln"
    assert info["postcode"] == "50733" and "district" not in info      # Ort nennt nur "Köln"
    assert info["floor"] == 4 and info["sqm"] == 53.13 and info["price"] == 408900
    assert info["outdoor_space"] is True and info["elevator"] is True
    assert info["year_built"] == 2026 and info["energy_class"] == "A+"
    assert "Balkon" in info["description"]


def test_wvm_detail_varianten():
    html = """<section class="section--banner details--units-banner"><h1>x</h1>
      <div class="text text--large">Neusser Straße 367 a, 50733 Köln</div></section>
      <ul class="list list--facts">
        <li><span class="label">Ort</span><span class="value">Köln - Nippes</span></li>
        <li><span class="label">Etage</span><span class="value">Erdgeschoss</span></li>
        <li><span class="label">Terrassen</span><span class="value">1</span></li>
        <li><span class="label">Tiefgarage Preis</span><span class="value">39.900 €</span></li>
      </ul>
      <div class="newarticle"><h3>Beschreibung</h3><div class="text">Kein Aufzug vorhanden.</div></div>"""
    info = wvm.parse_detail(html)
    assert info["district"] == "Nippes" and info["postcode"] == "50733"
    assert info["floor"] == 0 and info["outdoor_space"] is True and info["parking"] is True
    assert info["elevator"] is False


def test_wvm_fetch_holt_details_nur_fuer_passende(tmp_path, monkeypatch, crit):
    from wohnbot.sources import base

    monkeypatch.setattr(base, "DATA_DIR", tmp_path)
    calls = []

    class FakeHttp:
        def get(self, url):
            calls.append(url)

            class R:
                text = read("wvm.html") if url == wvm.URL else read("wvm_detail.html")
            return R()

    cfg = load_config()
    ls = wvm.fetch(cfg, FakeHttp())
    details = sorted(u.rsplit("-", 1)[-1] for u in calls[1:])
    # Nippes-Karten we-19/we-01 und die "Köln"-Karte we-29 (77 m², 548.900 €) passen sonst;
    # we-85 (53 m²) und we-78 (729.900 €) nicht -> keine Abfrage.
    assert calls[0] == wvm.URL and details == ["01", "19", "29"]
    assert by_id(ls, "neusser-strasse-367-we-29").postcode == "50733"
    # zweiter Lauf kommt aus dem Cache
    calls.clear()
    wvm.fetch(cfg, FakeHttp())
    assert calls == [wvm.URL]


# --- Cloudberry -----------------------------------------------------------

@pytest.fixture(scope="module")
def trio():
    return cloudberry.parse(read("cloudberry_trio.html"), "trio-am-nordpark")


def test_cloudberry_extract_objects():
    objs = cloudberry.extract_objects(read("cloudberry_trio.html"))
    assert len(objs) == 19
    o = next(o for o in objs if o["objektnummer"] == "5523-18")
    assert o["name"] == "TRIO am Nordpark: Viel Platz für Wohnen, Leben und Arbeiten"   # ":" im String
    assert o["availability"] == "sold" and o["floors"] == "" and o["price"] == "494900"


def test_cloudberry_js_literal_robust():
    html = """<script>const allObjects = [
        {objektnummer: "1-01", detailLink: '/projekte/objekte/a-b', name: "Say \\"hi\\": {x}, [y]",
         rooms: 3, livingSpace: "80,5", price: "450000", availability: "available",},
        {objektnummer: "1-02", detailLink: "/projekte/objekte/c", rooms: "2", livingSpace: "70",
         price: "", availability: "reserved"},
    ];</script>"""
    objs = cloudberry.extract_objects(html)
    assert [o["objektnummer"] for o in objs] == ["1-01", "1-02"]
    assert objs[0]["name"] == 'Say "hi": {x}, [y]' and objs[0]["rooms"] == "3"
    ls = cloudberry.parse(html, "trio-am-nordpark")
    assert [l.source_id for l in ls] == ["1-01"]
    assert ls[0].sqm == 80.5 and ls[0].url == "https://cloudberry.de/projekte/objekte/a-b"
    assert cloudberry.extract_objects("<html>kein Array</html>") == []


def test_cloudberry_trio(trio, crit):
    assert_sane(trio, 10)
    assert len(trio) == 16                              # 19 Einheiten, davon 2 verkauft, 1 reserviert
    ids = {l.source_id for l in trio}
    assert not ids & {"5523-07", "5523-18", "5523-21"}
    for l in trio:
        assert l.source == "cloudberry" and l.kind == "kauf" and l.price_type == "kauf"
        assert l.postcode == "50733" and l.district == "Nippes" and "Kretzerstraße 9" in l.address
        assert "erbbaurecht" in l.flags and l.year_built == 2028
        assert l.url.startswith("https://cloudberry.de/projekte/objekte/trio-am-nordpark-")
        assert not l.title.startswith("*")              # Besichtigungshinweis ist kein Titel
    u = next(l for l in trio if l.source_id == "5523-13")
    assert (u.price, u.sqm, u.rooms) == (589900, 95, 3)
    assert next(l for l in trio if l.source_id == "5523-24").outdoor_space is True   # "...mit grosser terrasse"
    k = {l.source_id for l in kept(cloudberry.parse(read("cloudberry_trio.html")), crit)}
    assert k == {"5523-11", "5523-12", "5523-13", "5523-17", "5523-23", "5523-24"}
