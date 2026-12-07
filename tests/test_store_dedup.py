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
