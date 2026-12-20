from wohnbot import notify
from wohnbot.models import Listing

ENV = ["WOHNBOT_SMTP_HOST", "WOHNBOT_SMTP_PORT", "WOHNBOT_SMTP_USER", "WOHNBOT_SMTP_PASSWORD",
       "WOHNBOT_MAIL_TO", "WOHNBOT_MAIL_FROM"]


def mk(**kw):
    base = dict(source="sparkasse", source_id="1", url="https://example.org/expose/1",
                title="Altbau mit Balkon <Nippes>", kind="kauf", price=389000, price_type="kauf",
                rooms=3, sqm=71.56, district="Nippes", flags=["altbau"])
    base.update(kw)
    return Listing(**base)


def test_ohne_konfiguration_keine_mail(monkeypatch):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    assert notify.smtp_config() is None
    assert notify.send_new_listings([mk()]) is False


def test_keine_neuen_keine_mail(monkeypatch):
    monkeypatch.setenv("WOHNBOT_SMTP_HOST", "smtp.example.org")
    assert notify.send_new_listings([]) is False


def test_nachricht_inhalt():
    msg = notify.build_message([mk(), mk(source_id="2", kind="miete", price=1900, price_type="warm")],
                               "bot@example.org", ["a@example.org", "b@example.org"], "https://dash.example")
    assert msg["Subject"] == "🏠 2 neue Wohnungen in Nippes"
    assert msg["To"] == "a@example.org, b@example.org"
    text = msg.get_body(("plain",)).get_content()
    assert "389.000 €" in text and "71.56 m²" in text and "1.900 € warm" in text and "Altbau" in text
    html = msg.get_body(("html",)).get_content()
    assert "&lt;Nippes&gt;" in html            # Titel wird HTML-escaped
    assert "https://dash.example" in html


def test_versand_mit_starttls(monkeypatch):
    for k, v in {"WOHNBOT_SMTP_HOST": "smtp.example.org", "WOHNBOT_SMTP_USER": "bot@example.org",
                 "WOHNBOT_SMTP_PASSWORD": "geheim", "WOHNBOT_MAIL_TO": "a@example.org"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("WOHNBOT_SMTP_PORT", raising=False)
    sent = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            sent["host"], sent["port"] = host, port
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def starttls(self, context):
            sent["tls"] = True
        def login(self, u, p):
            sent["login"] = (u, p)
        def send_message(self, m):
            sent["subject"] = m["Subject"]

    monkeypatch.setattr(notify.smtplib, "SMTP", FakeSMTP)
    assert notify.send_new_listings([mk()]) is True
    assert sent == {"host": "smtp.example.org", "port": 587, "tls": True,
                    "login": ("bot@example.org", "geheim"), "subject": "🏠 1 neue Wohnung in Nippes"}
