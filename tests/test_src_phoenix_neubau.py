from pathlib import Path

from wohnbot.config import load_config
from wohnbot.filter import enrich_from_text, evaluate
from wohnbot.sources import phoenix_neubau

F = Path(__file__).parent / "fixtures"


def test_phoenix_neubau_einheiten():
    ls = phoenix_neubau.parse((F / "phoenix_neubau.html").read_text(encoding="utf-8"))
    assert len(ls) == 8                                  # 8 Wohnungen, Projektübersicht übersprungen
    assert len({l.id for l in ls}) == 8
    prices = sorted(l.price for l in ls)
    assert prices[0] == 198000 and prices[-1] == 993000
    u = next(l for l in ls if l.price == 529000)
    assert (u.sqm, u.rooms, u.postcode, u.district, u.outdoor_space) == (76.59, 3, "50733", "Nippes", True)
    assert u.url.startswith("https://phoenix-handelshaus.de/") and "#" in u.url


def test_phoenix_neubau_passende():
    crit = load_config()["criteria"]
    kept = []
    for l in phoenix_neubau.parse((F / "phoenix_neubau.html").read_text(encoding="utf-8")):
        enrich_from_text(l)
        if evaluate(l, crit).keep:
            kept.append(l.price)
    assert sorted(kept) == [529000, 552000, 575000]
