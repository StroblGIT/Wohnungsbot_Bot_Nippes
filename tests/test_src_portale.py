"""Tests für die Quellen vonovia und immobiliende gegen gespeicherte Original-Antworten
(tests/fixtures, Stand 2027-01-01).

vonovia_list_*.json: alle Seiten der Köln-Suche als Liste roher API-Antworten.
vonovia_expose.html: Miete Escher Str. 110 (Warmmiete), vonovia_expose_kauf.html: Kauf Sechzigstr. 111,
vonovia_expose_kauf2.html: Kauf Spechtstr. 16 (Ausstattung als Absätze statt Badges).
immobiliende_kauf.html / _kauf_p2.html / _miete.html: Köln-Listen Seite 1/2 bzw. Miete.
"""
import json
from pathlib import Path

import pytest
import requests

from wohnbot.config import load_config
from wohnbot.filter import enrich_from_text, evaluate
from wohnbot.sources import base, immobiliende, vonovia
from wohnbot.sources.base import apply_details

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


def http_error(code: int) -> requests.HTTPError:
    r = requests.Response()
    r.status_code = code
    return requests.HTTPError(f"{code} Client Error", response=r)


class Resp:
    def __init__(self, text: str = "", data=None):
        self.text = text
        self._data = data

    def json(self):
        return self._data


# --- Vonovia: Liste --------------------------------------------------------

def vonovia_all(kind):
    return [l for page in json.loads(read(f"vonovia_list_{kind}.json")) for l in vonovia.parse_list(page, kind)]


def test_vonovia_liste_miete():
    ls = vonovia_all("miete")
    assert len(ls) == 24
    assert_sane(ls)
    assert all(l.kind == "miete" and l.price_type == "kalt" for l in ls)
    assert all(l.offer_type == "wohnungsunternehmen" for l in ls)
    assert all(l.url.startswith("https://www.vonovia.de/zuhause-finden/immobilien/") for l in ls)
    assert all(l.image_url == "" and l.description == "" for l in ls)   # keine Texte/Bilder übernehmen
    escher = next(l for l in ls if l.source_id == "0458110008")
    assert (escher.postcode, escher.district) == ("50739", "Nippes")
    assert escher.address == "Escher Str. 110, 50739 Köln OT Nippes"
    # Stadtteil aus "ort"; die Platzhalter-Koordinaten der Mieten werden nicht benutzt
    assert all(l.district and "lage_geschaetzt" not in l.flags for l in ls)
    assert next(l for l in ls if l.source_id == "0516160008").district == "Niehl"


def test_vonovia_zimmer_aus_titel_korrigiert_falsches_feld():
    ls = {l.source_id: l for l in vonovia_all("miete")}
    assert ls["1439950008"].title.startswith("Moderne 2-Zimmer-Wohnung")   # API: anzahl_zimmer = 1
    assert ls["1439950008"].rooms == 2


def test_vonovia_liste_kauf_bekannte_objekte():
    ls = vonovia_all("kauf")
    assert len(ls) == 78
    assert_sane(ls)
    assert all(l.kind == "kauf" and l.price_type == "kauf" for l in ls)
    by_id = {l.source_id: l for l in ls}
    sechzig = by_id["0598070001"]      # Sechzigstr. 111, vermietet
    assert (sechzig.postcode, sechzig.sqm, sechzig.rooms, sechzig.price) == ("50733", 70.41, 3, 199000)
    assert sechzig.district == "Nippes" and sechzig.flags == ["lage_geschaetzt"]   # lat/lng in NIPPES_BBOX
    etzel = by_id["0552590006"]        # Etzelstr. 233: echte Koordinaten außerhalb der Box, PLZ nicht 50733
    assert (etzel.postcode, etzel.sqm, etzel.price) == ("50739", 77, 249000)
    assert etzel.district == "außerhalb (laut Koordinaten)" and etzel.flags == []
    assert by_id["0555610002"].sqm is None      # groesse = 0 -> unbekannt


@pytest.mark.parametrize("title,rooms", [
    ("Moderne 2-Zimmer-Wohnung in Köln-Kalk!", 2),
    ("Kapitalanlage in Nippes - vermietete 3-Zi-ETW im EG", 3),
    ("KAPITALANLAGE - vermietete 3 Zi-ETW mit Loggia", 3),
    ("Freie 4-Zi-Eigentumswohnung", 4),
    ("Helle 2,5-Zimmer-Wohnung", 2.5),
    ("Freie Dreizimmer Eigentumswohnung mit 2 Loggien", 3),
    ("Kleine 1 Zimmer-Wohnung in Köln Nippes", 1),
    ("Schön hier zu wohnen.", None),
    ("Ein Ort zum Ankommen", None),
    ("Über 100 m² Wohnfläche", None),
])
def test_vonovia_rooms_from_title(title, rooms):
    assert vonovia.rooms_from_title(title) == rooms


# --- Vonovia: Exposé ------------------------------------------------------

def test_vonovia_expose_miete_warmmiete():
    info = vonovia.parse_detail(read("vonovia_expose.html"))
    assert info["price"] == 1362.56 and info["price_type"] == "warm"
    assert info["rooms"] == 2 and info["sqm"] == 59.48
    assert info["year_built"] == 1953 and info["energy_class"] == "C"
    assert info["outdoor_space"] is True
    assert "floor" not in info           # "Dachgeschoß" -> Stockwerk unbekannt
    assert "_vermietet" not in info


def test_vonovia_expose_kauf_vermietet_ohne_balkon():
    info = vonovia.parse_detail(read("vonovia_expose_kauf.html"))
    assert info["rooms"] == 3 and info["sqm"] == 70.41
    assert info["floor"] == 0 and info["year_built"] == 1955 and info["energy_class"] == "E"
    assert info["outdoor_space"] is False        # Ausstattung "ohne Balkon/Terrasse"
    assert info["_vermietet"] is True            # Status "Vermietet"
    assert "price" not in info                   # Kaufpreis bleibt aus der Liste


def test_vonovia_expose_kauf_ausstattung_als_absaetze():
    info = vonovia.parse_detail(read("vonovia_expose_kauf2.html"))   # Spechtstr. 16, 50735
    assert info["rooms"] == 3.5 and info["sqm"] == 80 and info["year_built"] == 1974
    assert info["outdoor_space"] is True         # <p>zwei Loggien</p> statt Badges
    assert info["parking"] is True               # "auf Wunsch mit Stellplatz"
    assert info["_vermietet"] is False           # Status "Unvermietet"


def test_vonovia_expose_leer():
    assert vonovia.parse_detail("<html></html>") == {}


@pytest.mark.parametrize("text,floor", [
    ("Erdgeschoss", 0), ("Wohnung / Erdgeschosswohnung / Kauf", 0), ("2. OG", 2),
    ("3. Obergeschoss", 3), ("Dachgeschoß", None), ("", None),
])
def test_vonovia_parse_floor(text, floor):
    assert vonovia.parse_floor(text) == floor


def test_vonovia_mit_filter():
    crit = load_config()["criteria"]
    by_id = {l.source_id: l for l in vonovia_all("kauf")}
    etzel = by_id["0552590006"]
    v = evaluate(enrich_from_text(etzel), crit)
    assert not v.keep and v.reasons == ["Lage außerhalb (laut Koordinaten)"]
    sechzig = by_id["0598070001"]
    apply_details(sechzig, vonovia.parse_detail(read("vonovia_expose_kauf.html")))
    v = evaluate(enrich_from_text(sechzig), crit)
    assert not v.keep and "kein Außenbereich" in v.reasons


class FakeVonoviaHttp:
    def __init__(self, block_code=None):
        self.calls = []
        self.block_code = block_code
        self.pages = {k: json.loads(read(f"vonovia_list_{k}.json")) for k in ("miete", "kauf")}

    def get(self, url, params=None, headers=None):
        self.calls.append(url)
        if self.block_code:
            raise http_error(self.block_code)
        if url == vonovia.TOKEN_URL:
            return Resp(data={"token": "t", "ttl": 900})
        if url == vonovia.LIST_URL:
            assert headers == {"X-VON-Search-Token": "t"}
            assert params["limit"] == 15 and params["city"] == "Köln"
            pages = self.pages[params["rentType"]]
            i = params["offset"] // 15
            return Resp(data=pages[i] if i < len(pages) else {"paging": {"info": {"count": 0}}, "results": []})
        if url.endswith("0598070001"):
            return Resp(read("vonovia_expose_kauf.html"))
        return Resp("<html></html>")


def test_vonovia_fetch_blaettert_und_holt_nur_passende_exposes(tmp_path, monkeypatch):
    monkeypatch.setattr(base, "DATA_DIR", tmp_path)
    cfg = load_config()
    http = FakeVonoviaHttp()
    ls = vonovia.fetch(cfg, http)
    assert len(ls) == 24 + 78
    assert http.calls.count(vonovia.LIST_URL) == 2 + 6
    exposes = [u for u in http.calls if "/zuhause-finden/" in u]
    assert any(u.endswith("0598070001") for u in exposes)
    assert len(exposes) == len(set(exposes)) <= vonovia.MAX_DETAIL_LOOKUPS
    by_url = {l.url: l for l in ls}
    assert all(by_url[u].postcode in ("50733", "50735", "50739") for u in exposes)
    sechzig = next(l for l in ls if l.source_id == "0598070001")
    assert "vermietet" in sechzig.flags and sechzig.outdoor_space is False and sechzig.floor == 0
    # zweiter Lauf: alles aus dem DetailCache, Markierung trotzdem da
    http2 = FakeVonoviaHttp()
    ls2 = vonovia.fetch(cfg, http2)
    assert not [u for u in http2.calls if "/zuhause-finden/" in u]
    assert "vermietet" in next(l for l in ls2 if l.source_id == "0598070001").flags


@pytest.mark.parametrize("code", [403, 429])
def test_vonovia_sperre_wird_gemeldet_nicht_umgangen(tmp_path, monkeypatch, code):
    monkeypatch.setattr(base, "DATA_DIR", tmp_path)
    http = FakeVonoviaHttp(block_code=code)
    with pytest.raises(PermissionError, match=f"HTTP {code}"):
        vonovia.fetch(load_config(), http)
    assert len(http.calls) == 1


# --- immobilien.de --------------------------------------------------------

def test_immobiliende_kauf():
    ls, total = immobiliende.parse(read("immobiliende_kauf.html"), "kauf")
    assert total == 93 and len(ls) == 24
    assert_sane(ls)
    assert all(l.kind == "kauf" and l.price_type == "kauf" for l in ls)
    assert all(l.url.startswith("https://www.immobilien.de/expose/") for l in ls)
    l = next(l for l in ls if l.source_id == "10149997")
    assert (l.postcode, l.district, l.sqm, l.rooms, l.price, l.floor) == ("50733", "Nippes", 50.09, 2, 259000, 1)
    assert l.address == "Josef-Bayer-Straße 8, Nippes, 50733 Köln"
    assert l.offer_type == "privat"                     # Anbieter OhneMakler
    assert next(l for l in ls if l.source_id == "10148404").year_built == 1930


def test_immobiliende_stadtbezirk_ist_kein_stadtteil():
    ls = {l.source_id: l for l in immobiliende.parse(read("immobiliende_kauf_p2.html"), "kauf")[0]}
    assert ls["10121523"].district == "Sülz"            # Karte: "Lindenthal", Anbieter: "Köln-Sülz"
    assert ls["10104022"].district == ""                # nur Bezirk "Lindenthal" bekannt
    assert ls["10144026"].district == "Riehl"           # mit Straße: Stadtteil
    argetra = ls["10143640"]                            # dieselbe Wohnung, Anbieter schreibt "Köln, Nippes"
    assert argetra.district == "Nippes" and argetra.flags == ["lage_pruefen"]
    assert argetra.offer_type == "makler"
    assert ls["10130642"].district == "Longerich"


def test_immobiliende_miete():
    ls, total = immobiliende.parse(read("immobiliende_miete.html"), "miete")
    assert total == 24 and len(ls) == 24
    assert_sane(ls)
    assert all(l.kind == "miete" and l.price_type == "kalt" for l in ls)   # Karten: "Kaltmiete"
    l = next(l for l in ls if l.source_id == "10138545")
    assert (l.price, l.sqm, l.rooms, l.district, l.postcode) == (1100, 75, 2, "Mauenheim", "50739")
    assert next(l for l in ls if l.source_id == "10146567").offer_type == "privat"   # "Von privat"


def test_immobiliende_ohne_trefferliste():
    with pytest.raises(ValueError):
        immobiliende.parse("<html><body>nichts</body></html>", "kauf")


@pytest.mark.parametrize("text,floor", [("EG", 0), ("1. OG", 1), ("11. OG", 11), ("DG", None), ("", None)])
def test_immobiliende_parse_floor(text, floor):
    assert immobiliende.parse_floor(text) == floor


class FakeImmoHttp:
    def __init__(self, fail=None, challenge=False):
        self.calls = []
        self.fail = fail
        self.challenge = challenge

    def get(self, url):
        self.calls.append(url)
        if self.fail:
            raise http_error(self.fail)
        if self.challenge:
            return Resp('<html><head><title>Just a moment...</title></head>'
                        '<script>window._cf_chl_opt={cType: "managed"};</script></html>')
        if "/mieten/" in url:
            return Resp(read("immobiliende_miete.html"))
        return Resp(read("immobiliende_kauf_p2.html" if "page=" in url else "immobiliende_kauf.html"))


def test_immobiliende_fetch_blaettert(monkeypatch):
    http = FakeImmoHttp()
    ls = immobiliende.fetch(load_config(), http)
    # Seite 3 liefert hier (Fixture) nichts Neues -> Abbruch; Miete passt auf eine Seite
    assert http.calls == [immobiliende.LIST_URL["kauf"], immobiliende.LIST_URL["kauf"] + "?page=2",
                          immobiliende.LIST_URL["kauf"] + "?page=3", immobiliende.LIST_URL["miete"]]
    assert len(ls) == 24 + 24 + 24
    assert len({l.id for l in ls}) == len(ls)


@pytest.mark.parametrize("code", [403, 429])
def test_immobiliende_sperre_wird_gemeldet_nicht_umgangen(code):
    http = FakeImmoHttp(fail=code)
    with pytest.raises(PermissionError, match=f"immobilien.de sperrt den Zugriff \\(HTTP {code}\\)"):
        immobiliende.fetch(load_config(), http)
    assert len(http.calls) == 1                         # kein zweiter Versuch


def test_immobiliende_bot_pruefung_wird_gemeldet():
    with pytest.raises(PermissionError, match="Bot-Prüfung"):
        immobiliende.fetch(load_config(), FakeImmoHttp(challenge=True))
