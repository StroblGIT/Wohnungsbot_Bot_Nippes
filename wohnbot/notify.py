"""E-Mail-Benachrichtigung bei neuen Wohnungen.

Konfiguration über Umgebungsvariablen (in GitHub: Settings → Secrets → Actions):
  WOHNBOT_SMTP_HOST      z. B. smtp.gmail.com, mail.gmx.net, smtp.web.de
  WOHNBOT_SMTP_PORT      587 (STARTTLS, Standard) oder 465 (SSL)
  WOHNBOT_SMTP_USER      Login des Absender-Postfachs
  WOHNBOT_SMTP_PASSWORD  Passwort bzw. App-Passwort
  WOHNBOT_MAIL_TO        Empfänger, mehrere mit Komma getrennt
  WOHNBOT_MAIL_FROM      optional, Standard = WOHNBOT_SMTP_USER
  WOHNBOT_DASHBOARD_URL  optional, Link zum Streamlit-Dashboard in der Mail
Fehlt etwas, wird keine Mail verschickt (kein Fehler).
"""
from __future__ import annotations

import html
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

from .models import Listing

log = logging.getLogger("wohnbot")

KIND_LABEL = {"miete": "Miete", "kauf": "Kauf", "versteigerung": "Versteigerung"}
FLAG_TEXT = {
    "altbau": "Altbau", "neubau_oder_effizient": "Neubau/effizient", "stellplatz": "Stellplatz",
    "lage_pruefen": "Lage prüfen", "lage_geschaetzt": "Lage per Koordinaten",
    "moebliert_auf_zeit": "möbliert auf Zeit", "warmmiete_geschaetzt": "warm geschätzt",
    "aussenbereich_unbekannt": "Balkon?", "erbbaurecht": "Erbbaurecht (zzgl. Erbbauzins)",
    "vermietet": "vermietet", "provisionsfrei": "provisionsfrei",
}


def smtp_config() -> dict[str, str] | None:
    cfg = {k: os.environ.get(f"WOHNBOT_{k.upper()}", "").strip()
           for k in ("smtp_host", "smtp_port", "smtp_user", "smtp_password", "mail_to", "mail_from")}
    if not (cfg["smtp_host"] and cfg["smtp_user"] and cfg["smtp_password"] and cfg["mail_to"]):
        return None
    cfg["smtp_port"] = cfg["smtp_port"] or "587"
    cfg["mail_from"] = cfg["mail_from"] or cfg["smtp_user"]
    return cfg


def _eur(v: float | None) -> str:
    return f"{v:,.0f} €".replace(",", ".") if v else "Preis ?"


def _line(l: Listing) -> str:
    price = _eur(l.price)
    if l.kind == "miete":
        price += " kalt" if l.price_type == "kalt" else " warm"
    size = " · ".join(x for x in [f"{l.sqm:g} m²" if l.sqm else "", f"{l.rooms:g} Zi." if l.rooms else ""] if x)
    return f"{KIND_LABEL.get(l.kind, '?')} · {price} · {size or 'Größe ?'} · {l.district or l.postcode or 'Lage ?'}"


def _subject(n: int, changes: list[dict]) -> str:
    parts = []
    if n:
        parts.append(f"🏠 {n} neue Wohnung in Nippes" if n == 1 else f"🏠 {n} neue Wohnungen in Nippes")
    if changes:
        parts.append(f"👀 Änderung: {changes[0]['label']}" if len(changes) == 1
                     else f"👀 {len(changes)} beobachtete Seiten geändert")
    return " · ".join(parts)


def build_message(new: list[Listing], sender: str, to: list[str], dashboard_url: str = "",
                  test: bool = False, changes: list[dict] | None = None) -> EmailMessage:
    changes = changes or []
    n = len(new)
    subject = ("[TEST] " if test else "") + _subject(n, changes)
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(to)

    text = [subject, ""]
    rows = []
    for l in new:
        flags = [FLAG_TEXT[f] for f in l.flags if f in FLAG_TEXT]
        text += [l.title or "Ohne Titel", "  " + _line(l), "  " + l.url,
                 ("  Hinweise: " + ", ".join(flags)) if flags else "", ""]
        rows.append(
            f'<tr><td style="padding:10px 0;border-bottom:1px solid #ddd">'
            f'<a href="{html.escape(l.url)}" style="font-weight:bold;font-size:15px">{html.escape(l.title or "Ohne Titel")}</a><br>'
            f'{html.escape(_line(l))}<br>'
            f'<span style="color:#666">Quelle: {html.escape(l.source)}'
            + (f' · {html.escape(", ".join(flags))}' if flags else "")
            + "</span></td></tr>")
    watch_html = ""
    if changes:
        text += ["Geänderte Seiten (bitte selbst anschauen):", ""]
        items = []
        for c in changes:
            text += [c["label"], "  " + c["url"]]
            text += ["  + " + a for a in c.get("added", [])]
            text += ["  - " + r for r in c.get("removed", [])] + [""]
            lines = "".join(f'<li style="color:#1a7f37">+ {html.escape(a)}</li>' for a in c.get("added", []))
            lines += "".join(f'<li style="color:#999"><s>{html.escape(r)}</s></li>' for r in c.get("removed", []))
            items.append(
                f'<li style="margin-bottom:10px"><a href="{html.escape(c["url"])}" style="font-weight:bold">'
                f'{html.escape(c["label"])}</a>'
                + (f'<br><span style="color:#666">{html.escape(c.get("hint", ""))}</span>' if c.get("hint") else "")
                + (f'<ul style="list-style:none;padding-left:8px;font-size:13px">{lines}</ul>' if lines else "")
                + "</li>")
        watch_html = f"<h3>Geänderte Seiten</h3><ul style='padding-left:18px'>{''.join(items)}</ul>"
    if dashboard_url:
        text.append(f"Dashboard: {dashboard_url}")
    msg.set_content("\n".join(t for t in text if t is not None))
    dash = f'<p><a href="{html.escape(dashboard_url)}">Zum Dashboard</a></p>' if dashboard_url else ""
    table = f"<table style='width:100%;border-collapse:collapse'>{''.join(rows)}</table>" if rows else ""
    msg.add_alternative(
        f'<html><body style="font-family:Arial,sans-serif;max-width:640px">'
        f"<h2>{html.escape(subject)}</h2>{table}{watch_html}"
        f"{dash}<p style='color:#999;font-size:12px'>Wohnungs-Bot Köln-Nippes</p></body></html>",
        subtype="html")
    return msg


def send_new_listings(new: list[Listing], test: bool = False) -> bool:
    """Verschickt eine Mail mit den neuen Wohnungen. Gibt True zurück, wenn verschickt."""
    return send_report(new, [], test)


def send_report(new: list[Listing], changes: list[dict], test: bool = False) -> bool:
    """Eine Mail mit neuen Wohnungen und geänderten beobachteten Seiten. True, wenn verschickt."""
    if not new and not changes:
        return False
    cfg = smtp_config()
    if cfg is None:
        log.info("E-Mail nicht konfiguriert (WOHNBOT_SMTP_*), %d neue Wohnungen / %d Seitenänderungen "
                 "nicht gemeldet", len(new), len(changes))
        return False
    to = [a.strip() for a in cfg["mail_to"].split(",") if a.strip()]
    msg = build_message(new, cfg["mail_from"], to, os.environ.get("WOHNBOT_DASHBOARD_URL", ""), test, changes)
    port = int(cfg["smtp_port"])
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(cfg["smtp_host"], port, context=ctx, timeout=30) as s:
            s.login(cfg["smtp_user"], cfg["smtp_password"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(cfg["smtp_host"], port, timeout=30) as s:
            s.starttls(context=ctx)
            s.login(cfg["smtp_user"], cfg["smtp_password"])
            s.send_message(msg)
    log.info("E-Mail mit %d neuen Wohnungen und %d Seitenänderungen an %d Empfänger verschickt",
             len(new), len(changes), len(to))
    return True
