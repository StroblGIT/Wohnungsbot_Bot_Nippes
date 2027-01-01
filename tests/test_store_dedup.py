from wohnbot import dedup, store
from wohnbot.models import Listing
from wohnbot.sources.base import parse_number
from wohnbot.sources.manual import clean_url, source_id_from_url


def mk(source="a", sid="1", **kw) -> Listing:
    base = dict(source=source, source_id=sid, url="https://x", kind="kauf", price=500000,
                rooms=3, sqm=80, postcode="50733")
    base.update(kw)
    return Listing(**base)


def test_merge_behaelt_first_seen_und_deaktiviert():
    db: dict = {}
    store.merge(db, [mk(sid="1"), mk(sid="2")], "a", "T1")
    new, upd = store.merge(db, [mk(sid="1")], "a", "T2")
    assert (new, upd) == (0, 1)
    assert db["a:1"].first_seen == "T1" and db["a:1"].last_seen == "T2"
    assert db["a:2"].active is False


def test_merge_andere_quelle_unberuehrt():
    db: dict = {}
    store.merge(db, [mk(source="a")], "a", "T1")
    store.merge(db, [], "b", "T2")
    assert db["a:1"].active


def test_save_load_roundtrip(tmp_path):
    db: dict = {}
    store.merge(db, [mk(flags=["altbau"])], "a", "T1")
    p = tmp_path / "l.json"
    store.save_listings(db, p)
    back = store.load_listings(p)
    assert back["a:1"].flags == ["altbau"] and back["a:1"].price == 500000


def test_dedup_quellenuebergreifend():
    db: dict = {}
    store.merge(db, [mk(source="a", price=500000, sqm=80.0)], "a", "T1")
    store.merge(db, [mk(source="b", price=505000, sqm=80.5)], "b", "T2")
    store.merge(db, [mk(source="c", price=600000, sqm=80.0)], "c", "T3")
    assert dedup.mark_duplicates(db) == 1
    assert db["b:1"].duplicate_of == "a:1"
    assert db["c:1"].duplicate_of == ""


def test_dedup_gleiche_quelle_nur_exakt():
    db: dict = {}
    store.merge(db, [
        mk(sid="1", price=325000, sqm=71.75, rooms=2),
        mk(sid="2", price=325000, sqm=71.75, rooms=2),   # Doppel-Inserat
        mk(sid="3", price=326000, sqm=71.75, rooms=2),   # andere Einheit
    ], "a", "T1")
    assert dedup.mark_duplicates(db) == 1
    assert db["a:3"].duplicate_of == ""


def test_parse_number():
    assert parse_number("565.000 €") == 565000
    assert parse_number("1.234,56 €") == 1234.56
    assert parse_number("3,5 Zi.") == 3.5
    assert parse_number("85 m²") == 85
    assert parse_number("ca. 100,5 m²") == 100.5
    assert parse_number("") is None


def test_manual_url_handling():
    u = "https://www.immobilienscout24.de/expose/173040518?utm_medium=social&referrer=taf"
    assert clean_url(u) == "https://www.immobilienscout24.de/expose/173040518"
    assert source_id_from_url(u) == "is24-173040518"


def test_dedup_neubau_aehnliche_einheiten_bleiben_getrennt():
    # Sparkasse listet TRIO-Wohnung 474.900 € / 75,65 m²; Cloudberry hat 474.900 € UND 479.900 € mit 75 m²
    spk = mk("sparkasse", "123", price=474900, sqm=75.65, first_seen="2026-12-01")
    c11 = mk("cloudberry", "11", price=474900, sqm=75, first_seen="2027-01-01")
    c17 = mk("cloudberry", "17", price=479900, sqm=75, first_seen="2027-01-01")
    db = {l.id: l for l in (spk, c11, c17)}
    assert dedup.mark_duplicates(db) == 1
    assert c11.duplicate_of == spk.id and c17.duplicate_of == ""


def test_dedup_aehnliches_anderes_projekt_nicht_zusammengelegt():
    # WvM-Wohnung steht exakt im Sparkasse-Portal; eine Phönix-Wohnung ist nur ähnlich
    spk = mk("sparkasse", "004", price=548900, sqm=77.05, first_seen="2026-12-01")
    wvm = mk("wvm", "we29", price=548900, sqm=77.05, first_seen="2027-01-01")
    phx = mk("phoenix_neubau", "x", price=552000, sqm=76.59, first_seen="2027-01-01")
    db = {l.id: l for l in (spk, wvm, phx)}
    assert dedup.mark_duplicates(db) == 1
    assert wvm.duplicate_of == spk.id and phx.duplicate_of == ""


def test_dedup_aehnlicher_preis_ohne_exakten_treffer_bleibt_duplikat():
    a = mk("sparkasse", "1", price=500000, sqm=80, first_seen="2026-12-01")
    b = mk("makler", "1", price=505000, sqm=80.5, first_seen="2027-01-01")
    db = {l.id: l for l in (a, b)}
    assert dedup.mark_duplicates(db) == 1 and b.duplicate_of == a.id


def test_dedup_uebernimmt_details_vom_duplikat():
    spk = mk("sparkasse", "1", price=474900, sqm=75.65, address="Köln", outdoor_space=None,
             flags=["aussenbereich_unbekannt"], first_seen="2026-12-01")
    cb = mk("cloudberry", "11", price=474900, sqm=75, address="Kretzerstraße 9, 50733 Köln", outdoor_space=True,
            year_built=2028, flags=["erbbaurecht"], first_seen="2027-01-01")
    dedup.mark_duplicates({l.id: l for l in (spk, cb)})
    assert spk.address == "Kretzerstraße 9, 50733 Köln" and spk.outdoor_space is True and spk.year_built == 2028
    assert "erbbaurecht" in spk.flags and "aussenbereich_unbekannt" not in spk.flags
