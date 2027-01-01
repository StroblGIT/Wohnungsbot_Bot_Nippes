"""Parser-Tests Phönix Handelshaus, BP Immobilien (onOffice-WP-Plugin) und Cakan (onOffice-Smartsite).

Fixtures: echte Seiten vom 2027-01-01 in tests/fixtures/.
"""
from pathlib import Path

import pytest

from wohnbot.sources import cakan, onoffice

F = Path(__file__).parent / "fixtures"
CAKAN_BASE = cakan.BROKERS["cakan"]["base"]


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
        assert l.kind in ("miete", "kauf")
        assert l.offer_type == "makler"
        if l.sqm is not None:
            assert 10 < l.sqm < 1000, l.sqm


class FakeHttp:
    """Liefert je URL eine vorbereitete Seite; unbekannte URLs -> Fehler."""

    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def get(self, url):
        self.calls.append(url)
        page = self.pages[url] if not callable(self.pages) else self.pages(url)

        class R:
            text = page
        return R()


# --- Phönix Handelshaus ------------------------------------------------------

def test_phoenix():
    ls = onoffice.parse(read("phoenix.html"), "phoenix")
    assert_sane(ls)
    l = ls[0]
    assert l.source_id == "9169"                      # numerische onOffice-ID statt Slug
    assert l.url.startswith("https://phoenix-handelshaus.de/9169-")
    assert (l.kind, l.price, l.price_type) == ("kauf", 198000, "kauf")
    assert (l.rooms, l.sqm, l.postcode, l.district) == (2, 42, "51103", "Kalk")
    assert l.image_url.startswith("https://image.onoffice.de/")   # <picture><img> statt style=url()


def test_phoenix_verlinkt_liste_statt_kaputtem_expose():
    base = onoffice.BROKERS["phoenix"]["urls"][0]
    http = FakeHttp({base: read("phoenix.html")})
    ls = onoffice.fetch_broker("phoenix", http)
    assert [l.url for l in ls] == [base] and ls[0].source_id == "9169"
    assert http.calls == [base]                       # keine Blätter-Links -> nur eine Anfrage


def test_phoenix_registriert():
    from wohnbot.sources.base import REGISTRY
    assert {"phoenix", "bpimmobilien", "cakan"} <= set(REGISTRY)


# --- BP Immobilien -----------------------------------------------------------

def test_bp_seite1_ohne_referenzen():
    ls, keys = onoffice.parse_page(read("bpimmobilien_p1.html"), "bpimmobilien")
    assert len(keys) == 20                            # alle Objekte der Seite, auch Referenzen
    assert_sane(ls, min_count=4)
    assert all("immobiliendetailansicht/" in l.url for l in ls)
    assert all(l.source_id.isdigit() for l in ls)
    titles = " | ".join(l.title for l in ls)
    # bekannte Nippes-Referenzen (2026-BP-807, 2026-BP-779) dürfen nicht auftauchen
    assert "2-Zimmer-Altbauwohnung in Nippes" not in titles
    assert "Altbauwohnung mit Balkon in Nippes" not in titles
    assert all(l.postcode != "50733" for l in ls)
    # Haus und Büro auf Seite 1 sind ebenfalls raus
    assert "Zweifamilienhaus" not in titles and "Büro" not in titles
    assert {l.kind for l in ls} == {"miete"}


def test_bp_referenzen_werden_am_statusband_erkannt():
    # ohne Statusfilter tauchen die Referenzen trotzdem nicht auf (sie haben keinen Exposé-Link) –
    # das Statusband ist aber das eigentliche Signal; hier isoliert geprüft:
    html = read("bpimmobilien_p1.html")
    from bs4 import BeautifulSoup
    wraps = BeautifulSoup(html, "lxml").select(".oo-listobjectwrap")
    status = [onoffice.status_of(w) for w in wraps]
    assert status.count("referenz") == 12 and status.count("") == 8


def test_bp_spaetere_seite_mit_referenzen_und_verkauft():
    ls, keys = onoffice.parse_page(read("bpimmobilien_p16.html"), "bpimmobilien")
    assert len(keys) == 9
    assert_sane(ls, min_count=3)
    titles = " | ".join(l.title for l in ls)
    assert "Westhoven" not in titles                  # Status "verkauft"
    assert "VERKAUFT" not in titles                   # Status "Referenz"
    assert "Ruhige 2-Zimmerwohnung in der Südstadt" in titles


def test_statusband_mit_link_wird_trotzdem_uebersprungen():
    # Röhricht verlinkt verkaufte Objekte weiterhin -> nur das Statusband verrät sie
    html = """<div class="oo-listobjectwrap">
      <a class="oo-listimage estate-status" href="https://x.de/immobilien-detailseite/12-a/"><span>verkauft</span></a>
      <div class="oo-listtitle">Schöne Wohnung</div>
      <div class="oo-listtd">Objektart</div><div class="oo-listtd">Wohnung</div>
      <div class="oo-listtd">Kaufpreis</div><div class="oo-listtd">300.000 €</div></div>
    <div class="oo-listobjectwrap">
      <a class="oo-listimage estate-status" href="https://x.de/immobilien-detailseite/13-b/"><span>Reserviert</span></a>
      <div class="oo-listtitle">Andere Wohnung</div>
      <div class="oo-listtd">Objektart</div><div class="oo-listtd">Wohnung</div>
      <div class="oo-listtd">Kaufpreis</div><div class="oo-listtd">300.000 €</div></div>
    <div class="oo-listobjectwrap">
      <a href="https://x.de/immobilien-detailseite/14-c/">x</a>
      <div class="oo-listtitle">VERMIETET Dritte Wohnung</div>
      <div class="oo-listtd">Objektart</div><div class="oo-listtd">Wohnung</div>
      <div class="oo-listtd">Kaltmiete</div><div class="oo-listtd">900 €</div></div>"""
    ls = onoffice.parse(html, "x")
    assert [l.source_id for l in ls] == ["13"]        # reserviert bleibt, verkauft/VERMIETET raus
    assert len(onoffice.parse(html, "x", skip_status=())) == 3


@pytest.mark.parametrize("href,sid", [
    ("https://www.roehricht-immobilien.de/immobilien-detailseite/373-freistehendes-einfamilienhaus/", "373"),
    ("https://bpimmobilien.de/immobiliendetailansicht/1653-renovierte-wohnung-in-zentraler-lage/", "1653"),
    ("https://phoenix-handelshaus.de/9169-zuverlaessige-mieter-suchen-neuen-vermieter?page_id=942", "9169"),
    ("https://x.de/expose/ohne-nummer/", "ohne-nummer"),
])
def test_object_id(href, sid):
    assert onoffice.object_id(href) == sid


REF_ONLY = """<div class="oo-listobjectwrap"><div class="oo-listimage estate-status"><span>Referenz</span></div>
  <div class="oo-listtitle">Alte Wohnung</div>
  <div class="oo-listtd">ImmoNr</div><div class="oo-listtd">2020-BP-1</div></div>
  <a href="https://bpimmobilien.de/immobilien-filter/page/3/">3</a>"""


def test_bp_blaettern_ueber_pfad_auch_durch_reine_referenzseiten():
    base = onoffice.BROKERS["bpimmobilien"]["urls"][0]
    http = FakeHttp({
        base: read("bpimmobilien_p1.html"),
        base + "page/2/": REF_ONLY,                    # nur Referenzen -> NICHT aufhören
        base + "page/3/": read("bpimmobilien_p16.html"),
        base + "page/4/": "<html><body>Keine Objekte</body></html>",   # leer -> Ende
    })
    ls = onoffice.fetch_broker("bpimmobilien", http)
    assert http.calls == [base, base + "page/2/", base + "page/3/", base + "page/4/"]
    ids = [l.source_id for l in ls]
    assert len(ids) == len(set(ids)) == 5 + 4
    assert all(l.source == "bpimmobilien" for l in ls)


def test_bp_blaettern_stoppt_bei_wiederholung():
    base = onoffice.BROKERS["bpimmobilien"]["urls"][0]
    p1 = read("bpimmobilien_p1.html")
    http = FakeHttp(lambda url: p1)                   # jede Seite liefert dasselbe
    ls = onoffice.fetch_broker("bpimmobilien", http)
    assert len(http.calls) == 2 and len(ls) == 5


def test_path_page_url():
    assert onoffice.path_page_url("https://x.de/liste/", 1) == "https://x.de/liste/"
    assert onoffice.path_page_url("https://x.de/liste/", 3) == "https://x.de/liste/page/3/"


# --- Cakan (Smartsite) ---------------------------------------------------------

def test_cakan_liste():
    ls, keys = cakan.parse_page(read("cakan_list.html"), "cakan", CAKAN_BASE)
    assert len(keys) == 9
    assert_sane(ls, min_count=4)
    by_id = {l.source_id: l for l in ls}
    assert "711" not in by_id                         # status-reference
    assert "735" not in by_id and "691" not in by_id   # Gewerbe (Titel)
    l = by_id["739"]
    assert l.url == CAKAN_BASE + "?id[obj0]=739"
    assert (l.kind, l.price, l.price_type, l.rooms, l.sqm) == ("kauf", 249000, "kauf", 3, 74)
    assert (l.postcode, l.district) == ("", "")       # Liste sagt nur "Köln"
    assert not l.title.startswith("+") and l.title.endswith("…")
    assert by_id["699"].district == "Niehl"           # "Köln / Niehl"
    assert by_id["709"].district == "Düsseldorf"      # fremder Ort -> Filter verwirft


def test_cakan_status_und_titel():
    assert cakan.clean_title("++ Jetzt in Betongold investieren ++") == "Jetzt in Betongold investieren"
    assert cakan.clean_title("+++ Tolle Kapitalanlage ++ TOP Lage +++") == "Tolle Kapitalanlage ++ TOP Lage"
    assert cakan.clean_title("++Gepflegte Wohnung mit Tiefgaragenstellp ...") == "Gepflegte Wohnung mit Tiefgaragenstellp…"
    for t in ("Großflächiges Restaurant mit Terrasse - ohne Ab…", "Moderne Gewerbeeinheit mit ca. 132 m²",
              "Baugrundstück im Stadtkern", "TOP Anlage ++ Mehrfamilienhaus mit 8 Einheiten"):
        assert cakan.SKIP_TITLE.search(t), t
    for t in ("Gepflegte 3-Zimmer-Wohnung mit Tiefgaragenstellp…", "Attraktive Maisonette-Wohnung mit Garage"):
        assert not cakan.SKIP_TITLE.search(t), t
    html = """<div class="object-object"><div class="pic"><a href="immobilien.xhtml?id[obj0]=5">
      <img src="https://image.onoffice.de/a.jpg"/><span class="status-sold"></span></a></div>
      <p class="hd"><a href="immobilien.xhtml?id[obj0]=5">Wohnung</a></p><p class="sub">Köln / Nippes</p></div>
      <div class="object-object"><div class="pic"><a href="immobilien.xhtml?id[obj0]=6">
      <img src="https://image.onoffice.de/b.jpg"/><span class="status-new"></span></a></div>
      <p class="hd"><a href="immobilien.xhtml?id[obj0]=6">Wohnung</a></p><p class="sub">Köln / Nippes</p>
      <ul class="data"><li><span><strong>Mietpreis</strong><span>1.200 €</span></span></li>
      <li><span><strong>Fläche</strong><span>80 m²</span></span></li></ul></div>"""
    ls, keys = cakan.parse_page(html, "cakan", CAKAN_BASE)
    assert keys == {"5", "6"}
    assert [l.source_id for l in ls] == ["6"]
    assert (ls[0].kind, ls[0].price, ls[0].price_type, ls[0].district) == ("miete", 1200, "kalt", "Nippes")


def test_cakan_detail():
    info = cakan.parse_detail(read("cakan_detail.html"))
    assert info["_type"] == "Wohnung" and cakan.is_flat(info)
    assert info["postcode"] == "50769" and info["address"] == "50769 Köln"
    assert (info["sqm"], info["rooms"]) == (74, 3)
    assert (info["kind"], info["price"], info["price_type"]) == ("kauf", 249000, "kauf")
    assert info["floor"] == 5 and info["year_built"] == 1981
    assert info["outdoor_space"] is True and info["parking"] is True   # "Balkon", "Tiefgaragenstellplatz"
    assert info["title"].endswith("Köln-Chorweiler")   # voller Titel statt gekürztem
    assert not cakan.is_flat({"_type": "Haus"}) and not cakan.is_flat({"_type": "Büro/Praxen"})
    assert cakan.is_flat({})


def test_cakan_fetch_blaettert_holt_exposes_und_wirft_nichtwohnungen_raus(tmp_path, monkeypatch):
    from wohnbot.config import load_config
    from wohnbot.sources import base as srcbase

    monkeypatch.setattr(srcbase, "DATA_DIR", tmp_path)
    detail = read("cakan_detail.html")
    lst = read("cakan_list.html")

    def pages(url):
        if "id[obj0]=" in url:
            return detail
        return lst                                    # Seite 2 = Wiederholung -> Ende

    http = FakeHttp(pages)
    ls = cakan.fetch_broker("cakan", load_config(), http)
    list_calls = [u for u in http.calls if "id[obj0]" not in u]
    assert list_calls == [CAKAN_BASE, CAKAN_BASE + "?p[obj0]=2"]
    # Exposés nur für Anzeigen ohne PLZ, die sonst passen: 739 (Köln, 74 m²) und 703 (Köln, 49 m²
    # ist zu klein -> nicht abgefragt); Düsseldorf/Rösrath/Niehl werden gar nicht erst abgefragt
    detail_calls = [u for u in http.calls if "id[obj0]" in u]
    assert detail_calls == [CAKAN_BASE + "?id[obj0]=739"]
    by_id = {l.source_id: l for l in ls}
    assert by_id["739"].postcode == "50769" and by_id["739"].title.endswith("Köln-Chorweiler")
    # zweiter Lauf: alles aus dem Cache
    http2 = FakeHttp(pages)
    cakan.fetch_broker("cakan", load_config(), http2)
    assert not [u for u in http2.calls if "id[obj0]" in u]


def test_cakan_nichtwohnung_laut_expose_fliegt_raus(tmp_path, monkeypatch):
    from wohnbot.config import load_config
    from wohnbot.sources import base as srcbase

    monkeypatch.setattr(srcbase, "DATA_DIR", tmp_path)
    haus = read("cakan_detail.html").replace("<span>Wohnung</span>", "<span>Haus</span>")
    lst = read("cakan_list.html")
    http = FakeHttp(lambda url: haus if "id[obj0]=" in url else lst)
    ls = cakan.fetch_broker("cakan", load_config(), http)
    assert "739" not in {l.source_id for l in ls}
