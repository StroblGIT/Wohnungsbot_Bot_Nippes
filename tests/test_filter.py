import pytest

from wohnbot.config import load_config
from wohnbot.filter import enrich_from_text, evaluate
from wohnbot.models import Listing

CRIT = load_config()["criteria"]


def mk(**kw) -> Listing:
    base = dict(source="t", source_id="1", url="https://x", kind="kauf", price=500000,
                price_type="kauf", rooms=3, sqm=80, postcode="50733", district="Nippes",
                outdoor_space=True)
    base.update(kw)
    return Listing(**base)


def test_is24_beispiel_passt():
    l = mk(price=565000, rooms=4, sqm=100)
    assert evaluate(l, CRIT).keep


@pytest.mark.parametrize("sqm,keep", [(69, False), (69.9, False), (70, True), (120, True)])
def test_qm_grenze(sqm, keep):
    assert evaluate(mk(sqm=sqm), CRIT).keep is keep


@pytest.mark.parametrize("rooms,keep", [(1.5, False), (2, True), (4, True), (4.5, True), (5, False)])
def test_zimmer_grenze(rooms, keep):
    assert evaluate(mk(rooms=rooms), CRIT).keep is keep


def test_kaufpreis_grenze():
    assert evaluate(mk(price=700000), CRIT).keep
    assert not evaluate(mk(price=700001), CRIT).keep


def test_warmmiete_und_geschaetzte_warmmiete():
    assert evaluate(mk(kind="miete", price=2300, price_type="warm"), CRIT).keep
    assert not evaluate(mk(kind="miete", price=2400, price_type="warm"), CRIT).keep
    # 2000 kalt + 80 m² * 3,5 = 2280 warm -> passt, aber markiert
    v = evaluate(mk(kind="miete", price=2000, price_type="kalt"), CRIT)
    assert v.keep and "warmmiete_geschaetzt" in v.flags
    # 2100 kalt + 280 = 2380 -> raus
    assert not evaluate(mk(kind="miete", price=2100, price_type="kalt"), CRIT).keep


def test_lage():
    assert not evaluate(mk(postcode="50667", district="Altstadt-Nord"), CRIT).keep
    v = evaluate(mk(postcode="50735", district=""), CRIT)
    assert v.keep and "lage_pruefen" in v.flags
    assert evaluate(mk(postcode="50735", district="Nippes"), CRIT).keep
    # anderer Stadtteil genannt -> raus, auch bei Teil-PLZ
    assert not evaluate(mk(postcode="50739", district="Bilderstöckchen"), CRIT).keep
    # "Nippes" im Titel reicht
    assert evaluate(mk(postcode="", district="", title="Altbau in Köln-Nippes"), CRIT).keep
    # Teil-PLZ, aber Titel nennt anderen Stadtteil -> raus (echter KSK-Fall)
    assert not evaluate(mk(postcode="50739", district="",
                           title="Attraktive 4-Zimmer-Wohnung mit Balkon in ruhiger Lage von Köln-Mauenheim"), CRIT).keep
    # Titel nennt Nippes UND Nachbarviertel -> Nippes gewinnt
    assert evaluate(mk(postcode="50733", district="", title="Nippes, nahe Riehl"), CRIT).keep
    # ganz ohne Lage: per Default verwerfen, optional behalten
    assert not evaluate(mk(postcode="", district=""), CRIT).keep
    v = evaluate(mk(postcode="", district=""), {**CRIT, "keep_unknown_location": True})
    assert v.keep and "lage_unbekannt" in v.flags


def test_aussenbereich_muss():
    assert not evaluate(mk(outdoor_space=False), CRIT).keep
    v = evaluate(mk(outdoor_space=None), CRIT)
    assert v.keep and "aussenbereich_unbekannt" in v.flags


def test_aufzug_ab_3og():
    assert evaluate(mk(floor=2, elevator=False), CRIT).keep
    assert not evaluate(mk(floor=3, elevator=False), CRIT).keep
    assert evaluate(mk(floor=4, elevator=True), CRIT).keep
    assert "aufzug_unbekannt" in evaluate(mk(floor=3), CRIT).flags


def test_wbs_ausschluss_aus_text():
    l = enrich_from_text(mk(description="Nur mit WBS. Schöne Wohnung."))
    assert l.wbs_required is True
    assert not evaluate(l, CRIT).keep
    l = enrich_from_text(mk(description="Kein WBS erforderlich."))
    assert l.wbs_required is False


def test_text_anreicherung_und_pluspunkte():
    l = enrich_from_text(mk(outdoor_space=None, title="Altbau mit Balkon", description="inkl. Tiefgarage"))
    assert l.outdoor_space and l.parking
    flags = evaluate(l, CRIT).flags
    assert "altbau" in flags and "stellplatz" in flags
    assert "neubau_oder_effizient" in evaluate(mk(energy_class="B"), CRIT).flags


def test_versteigerung_verkehrswert():
    assert evaluate(mk(kind="versteigerung", price_type="verkehrswert", price=450000), CRIT).keep


def test_nippes_mit_nachbarviertel_im_titel_wird_markiert():
    l = mk(title="2-Zi-Wohnung Köln-Nippes/Mauenheim", district="", postcode="50739")
    v = evaluate(l, CRIT)
    assert v.keep and "lage_pruefen" in v.flags
    l = mk(title="Schöne Wohnung in Nippes", district="Mauenheim", postcode="50739")
    v = evaluate(l, CRIT)
    assert v.keep and "lage_pruefen" in v.flags
    assert "lage_pruefen" not in evaluate(mk(title="Altbau in Nippes"), CRIT).flags


def test_koordinaten_ausserhalb_verworfen():
    assert not evaluate(mk(district="außerhalb (laut Koordinaten)", postcode="50739"), CRIT).keep


def test_loggien_zaehlen_als_aussenbereich():
    l = enrich_from_text(mk(title="3,5-Zimmer mit zwei Loggien", outdoor_space=None))
    assert l.outdoor_space is True
