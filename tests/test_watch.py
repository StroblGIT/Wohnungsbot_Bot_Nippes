from pathlib import Path

import pytest

from wohnbot import notify, watch
from wohnbot.filter import enrich_from_text
from wohnbot.models import Listing

TARGET = {"name": "gwg", "label": "GWG – freie Wohnungen", "url": "https://example.org/gwg", "selector": ".item-page",
          "hint": "162 Wohnungen in Nippes"}
PAGE = """<html><body><nav>Menü Über uns</nav>
<div class="item-page"><h1>Sie suchen eine Wohnung?</h1><p>Momentan haben wir keine freien Wohnungen im Angebot.</p>
<script>var t = {t};</script></div><footer>Impressum</footer></body></html>"""


def page(body_text: str, token: str = "1") -> str:
    return PAGE.replace("Momentan haben wir keine freien Wohnungen im Angebot.", body_text).replace("{t}", token)


def test_extract_ignoriert_menue_und_skripte():
    lines = watch.extract_lines(page("Keine Wohnungen.", "12345"), ".item-page")
    assert lines == ["Sie suchen eine Wohnung?", "Keine Wohnungen."]


def test_erster_abruf_meldet_nichts_dann_aenderung():
    state: dict = {}
    assert watch.update(state, TARGET, page("Keine Wohnungen."), "2027-01-01T10:00:00+00:00") is None
    assert state["gwg"]["since"] == "2027-01-01T10:00:00+00:00" and state["gwg"]["last_changed"] == ""
    # nur ein Skript-Token ändert sich -> keine Meldung
    assert watch.update(state, TARGET, page("Keine Wohnungen.", "999"), "2027-01-02T10:00:00+00:00") is None
    change = watch.update(state, TARGET, page("3-Zimmer-Wohnung, Xantener Str., 78 m², frei ab 1.3."),
                          "2027-01-03T10:00:00+00:00")
    assert change["added"] == ["3-Zimmer-Wohnung, Xantener Str., 78 m², frei ab 1.3."]
    assert change["removed"] == ["Keine Wohnungen."]
    assert state["gwg"]["last_changed"] == "2027-01-03T10:00:00+00:00"
    assert state["gwg"]["since"] == "2027-01-01T10:00:00+00:00"
    # unverändert: Änderungsdatum und Diff bleiben stehen
    assert watch.update(state, TARGET, page("3-Zimmer-Wohnung, Xantener Str., 78 m², frei ab 1.3."),
                        "2027-01-04T10:00:00+00:00") is None
    assert state["gwg"]["last_changed"] == "2027-01-03T10:00:00+00:00"
    assert state["gwg"]["added"]


class FakeHttp:
    def __init__(self, pages):
        self.pages = pages

    def get(self, url):
        if isinstance(self.pages[url], Exception):
            raise self.pages[url]
        return type("R", (), {"text": self.pages[url]})()


def test_run_fehler_stoppt_nicht_und_alte_seiten_werden_vergessen(tmp_path: Path):
    other = {**TARGET, "name": "kaputt", "url": "https://example.org/kaputt"}
    cfg = {"watch": [TARGET, other]}
    state = {"entfernt": {"hash": "x"}}
    http = FakeHttp({TARGET["url"]: page("Keine."), other["url"]: ConnectionError("weg")})
    changes, status = watch.run(cfg, http, "2027-01-01T10:00:00+00:00", state)
    assert changes == [] and status["gwg"]["ok"] and not status["kaputt"]["ok"]
    assert "entfernt" not in state and state["kaputt"]["ok"] is False
    watch.save_state(state, tmp_path / "w.json")
    assert watch.load_state(tmp_path / "w.json")["gwg"]["hash"] == state["gwg"]["hash"]
    # kaputte Seite später erreichbar: erster Stand, keine Meldung
    http.pages[other["url"]] = page("Jetzt da.")
    changes, _ = watch.run(cfg, http, "2027-01-02T10:00:00+00:00", state)
    assert changes == []


def test_mail_mit_seitenaenderung():
    change = {"name": "gwg", "label": "GWG – freie Wohnungen", "url": "https://example.org/gwg",
              "hint": "162 Wohnungen in Nippes", "added": ["3 Zimmer <78 m²>"], "removed": ["Keine."]}
    msg = notify.build_message([], "bot@example.org", ["a@example.org"], changes=[change])
    assert msg["Subject"] == "👀 Änderung: GWG – freie Wohnungen"
    assert "+ 3 Zimmer <78 m²>" in msg.get_body(("plain",)).get_content()
    assert "3 Zimmer &lt;78 m²&gt;" in msg.get_body(("html",)).get_content()
    l = Listing(source="x", source_id="1", url="https://example.org/1", kind="kauf", price=1, title="t")
    both = notify.build_message([l], "b@example.org", ["a@example.org"], changes=[change, change])
    assert both["Subject"] == "🏠 1 neue Wohnung in Nippes · 👀 2 beobachtete Seiten geändert"


def test_send_report_ohne_alles_keine_mail():
    assert notify.send_report([], []) is False


@pytest.mark.parametrize("title,kind,expected", [
    ("Vermietete 3-Zimmer-Wohnung als Kapitalanlage", "kauf", {"vermietet"}),
    ("Ideal als Kapitalanlage oder Eigennutzung", "kauf", set()),
    ("Perfekte Kapitalanlage im Neubau", "kauf", set()),
    ("Bezugsfreie Wohnung, derzeit nicht vermietet", "kauf", set()),
    ("Unvermietete Altbauwohnung", "kauf", set()),
    ("Neubau auf Erbbaugrundstück", "kauf", {"erbbaurecht"}),
    ("Vermietete Wohnung", "miete", set()),
])
def test_flags_vermietet_erbbaurecht(title, kind, expected):
    l = enrich_from_text(Listing(source="x", source_id="1", url="https://e.org", title=title, kind=kind))
    assert set(l.flags) & {"vermietet", "erbbaurecht"} == expected
