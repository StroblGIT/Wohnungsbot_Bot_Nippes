"""Streamlit-Dashboard für den Wohnungs-Bot Köln-Nippes.

Lokal:  streamlit run app.py
Cloud:  Streamlit Community Cloud, verbunden mit dem privaten GitHub-Repo.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

from wohnbot import store, watch

st.set_page_config(page_title="Wohnungssuche Nippes", page_icon="🏠", layout="wide")

FLAG_LABELS = {
    "altbau": ("Altbau", "plus"),
    "neubau_oder_effizient": ("Neubau/effizient", "plus"),
    "stellplatz": ("Stellplatz", "plus"),
    "aussenbereich_unbekannt": ("Balkon?", "unknown"),
    "aufzug_unbekannt": ("Aufzug?", "unknown"),
    "lage_pruefen": ("Lage prüfen", "warn"),
    "lage_unbekannt": ("Lage?", "unknown"),
    "lage_geschaetzt": ("Lage per Koordinaten", "warn"),
    "moebliert_auf_zeit": ("möbliert auf Zeit", "warn"),
    "zimmer_unbekannt": ("Zimmer?", "unknown"),
    "qm_unbekannt": ("m²?", "unknown"),
    "preis_unbekannt": ("Preis?", "unknown"),
    "warmmiete_geschaetzt": ("warm geschätzt", "unknown"),
    "art_unbekannt": ("Miete/Kauf?", "unknown"),
    "erbbaurecht": ("Erbbaurecht", "warn"),
    "provisionsfrei": ("provisionsfrei", "plus"),
    "vermietet": ("vermietet", "warn"),
}
BADGE_COLOR = {"plus": "green", "warn": "orange", "unknown": "gray"}
KIND_LABEL = {"miete": "Miete", "kauf": "Kauf", "versteigerung": "Versteigerung"}


@st.cache_data(ttl=300)
def load() -> tuple[pd.DataFrame, list[dict]]:
    listings = store.load_listings()
    df = pd.DataFrame([l.to_dict() for l in listings.values()])
    if not df.empty:
        df["first_seen_dt"] = pd.to_datetime(df["first_seen"], utc=True, errors="coerce")
    return df, store.load_runs()


def fmt_eur(v) -> str:
    if v is None or pd.isna(v):
        return "–"
    return f"{v:,.0f} €".replace(",", ".")


def fmt_num(v, unit="") -> str:
    if v is None or pd.isna(v):
        return "–"
    return f"{v:g}".replace(".", ",") + unit


df, runs = load()

st.title("🏠 Wohnungssuche Köln-Nippes")
st.caption("2–4 Zimmer · ab 70 m² · Miete bis 2.300 € warm · Kauf bis 700.000 € · Balkon/Garten Pflicht")

if df.empty:
    st.info("Noch keine Anzeigen gespeichert. Der Bot läuft täglich über GitHub Actions.")
    st.stop()

# --- Sidebar-Filter --------------------------------------------------------
with st.sidebar:
    st.header("Filter")
    kinds = st.multiselect("Art", ["miete", "kauf", "versteigerung"],
                           default=["miete", "kauf", "versteigerung"],
                           format_func=lambda k: KIND_LABEL[k])
    rooms = st.slider("Zimmer", 1.0, 6.0, (2.0, 4.5), 0.5)
    sqm_min = st.number_input("m² mindestens", 0, 300, 70, 5)
    max_rent = st.number_input("Miete max. (€)", 0, 5000, 2300, 100)
    max_buy = st.number_input("Kaufpreis max. (€)", 0, 2_000_000, 700_000, 25_000)
    sources = sorted(df["source"].unique())
    src_sel = st.multiselect("Quellen", sources, default=sources)
    new_days = st.selectbox("Nur neu seit", [None, 1, 3, 7, 14, 30],
                            format_func=lambda d: "alle" if d is None else f"{d} Tagen")
    show_inactive = st.checkbox("Auch nicht mehr online", False)
    show_dupes = st.checkbox("Duplikate zeigen", False)
    sort_by = st.selectbox("Sortierung", ["Neueste", "Preis ↑", "€/m² ↑", "m² ↓"])

view = df[df["kind"].isin(kinds) | (df["kind"] == "")]
view = view[view["source"].isin(src_sel)]
view = view[view["rooms"].isna() | view["rooms"].between(*rooms)]
view = view[view["sqm"].isna() | (view["sqm"] >= sqm_min)]
is_rent = view["kind"] == "miete"
view = view[view["price"].isna()
            | (is_rent & (view["price"] <= max_rent))
            | (~is_rent & (view["price"] <= max_buy))]
if not show_inactive:
    view = view[view["active"]]
if not show_dupes:
    view = view[view["duplicate_of"].fillna("") == ""]
if new_days:
    cutoff = datetime.now(timezone.utc) - timedelta(days=new_days)
    view = view[view["first_seen_dt"] >= cutoff]

sort_map = {
    "Neueste": ("first_seen_dt", False),
    "Preis ↑": ("price", True),
    "€/m² ↑": ("price_per_sqm", True),
    "m² ↓": ("sqm", False),
}
col, asc = sort_map[sort_by]
view = view.sort_values(col, ascending=asc, na_position="last")

# --- Kennzahlen --------------------------------------------------------------
active = df[df["active"] & (df["duplicate_of"].fillna("") == "")]
week = datetime.now(timezone.utc) - timedelta(days=7)
med = active.groupby("kind")["price_per_sqm"].median().to_dict()
last_run = runs[-1]["ts"] if runs else None

c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Aktive Angebote", len(active))
c2.metric("Neu (7 Tage)", int((active["first_seen_dt"] >= week).sum()))
c3.metric("Ø €/m² Kauf (Median)", fmt_eur(med.get("kauf")))
c4.metric("Ø €/m² Miete (Median)", fmt_num(round(med["miete"], 2), " €") if "miete" in med else "–")
c5.metric("Letzter Lauf",
          pd.to_datetime(last_run).tz_convert("Europe/Berlin").strftime("%d.%m. %H:%M") if last_run else "–")

watched = watch.load_state()
tab_cards, tab_table, tab_watch, tab_sources = st.tabs(
    [f"Angebote ({len(view)})", "Tabelle", f"Beobachtete Seiten ({len(watched)})", "Quellen"])

# --- Karten -----------------------------------------------------------------
with tab_cards:
    if view.empty:
        st.write("Keine Treffer mit diesen Filtern.")
    recent = datetime.now(timezone.utc) - timedelta(days=2)
    for _, r in view.iterrows():
        with st.container(border=True):
            left, right = st.columns([3, 1])
            with left:
                new_tag = "🆕 " if pd.notna(r["first_seen_dt"]) and r["first_seen_dt"] >= recent else ""
                gone = " ~~(nicht mehr online)~~" if not r["active"] else ""
                st.markdown(f"#### {new_tag}[{r['title'] or 'Ohne Titel'}]({r['url']}){gone}")
                loc = " · ".join(x for x in [r["address"], r["district"]] if x)
                st.caption(f"{KIND_LABEL.get(r['kind'], '?')} · {r['source']} · {loc or 'Lage unbekannt'}")
                badges = []
                for f in r["flags"] or []:
                    label, kind = FLAG_LABELS.get(f, (f, "unknown"))
                    badges.append(f":{BADGE_COLOR[kind]}-badge[{label}]")
                if r.get("duplicate_of"):
                    badges.append(f":violet-badge[Duplikat von {r['duplicate_of']}]")
                if badges:
                    st.markdown(" ".join(badges))
            with right:
                price_label = "Warmmiete" if r["kind"] == "miete" and r["price_type"] != "kalt" else (
                    "Kaltmiete" if r["kind"] == "miete" else
                    "Verkehrswert" if r["kind"] == "versteigerung" else "Kaufpreis")
                st.markdown(f"**{fmt_eur(r['price'])}**  \n<small>{price_label}</small>",
                            unsafe_allow_html=True)
                ppsqm = r["price_per_sqm"]
                ref = med.get(r["kind"])
                delta = ""
                if pd.notna(ppsqm) and ref:
                    pct = (ppsqm / ref - 1) * 100
                    delta = f" ({pct:+.0f} % ggü. Median)"
                st.markdown(f"{fmt_num(r['sqm'], ' m²')} · {fmt_num(r['rooms'], ' Zi.')}  \n"
                            f"<small>{(fmt_eur(ppsqm) + '/m²' if pd.notna(ppsqm) else '– €/m²')}{delta}</small>",
                            unsafe_allow_html=True)
                if pd.notna(r["first_seen_dt"]):
                    st.caption("gefunden " + r["first_seen_dt"].tz_convert("Europe/Berlin").strftime("%d.%m.%Y"))

# --- Tabelle ----------------------------------------------------------------
with tab_table:
    cols = ["first_seen_dt", "kind", "title", "price", "sqm", "rooms", "price_per_sqm",
            "district", "source", "flags", "url"]
    st.dataframe(
        view[cols],
        hide_index=True,
        width="stretch",
        column_config={
            "first_seen_dt": st.column_config.DatetimeColumn("Gefunden", format="DD.MM.YY"),
            "kind": "Art", "title": "Titel", "district": "Lage", "source": "Quelle",
            "price": st.column_config.NumberColumn("Preis", format="%.0f €"),
            "sqm": st.column_config.NumberColumn("m²", format="%.0f"),
            "rooms": st.column_config.NumberColumn("Zi.", format="%.1f"),
            "price_per_sqm": st.column_config.NumberColumn("€/m²", format="%.0f"),
            "flags": st.column_config.ListColumn("Hinweise"),
            "url": st.column_config.LinkColumn("Link", display_text="öffnen"),
        },
    )
    st.download_button("Als CSV herunterladen", view[cols].to_csv(index=False).encode("utf-8"),
                       "wohnungen_nippes.csv", "text/csv")

# --- Beobachtete Seiten ---------------------------------------------------------
def _de(ts: str) -> str:
    return pd.to_datetime(ts).tz_convert("Europe/Berlin").strftime("%d.%m.%Y %H:%M") if ts else "–"


with tab_watch:
    st.caption("Seiten ohne einzelne Angebote (Genossenschaften, Neubauprojekte). Der Bot meldet per Mail, "
               "wenn sich dort etwas ändert. Die Seiten stehen in `config.yaml` unter `watch`.")
    if not watched:
        st.write("Noch nicht geprüft. Die Seiten werden beim nächsten Lauf zum ersten Mal abgerufen.")
    recent = datetime.now(timezone.utc) - timedelta(days=7)
    for name, w in watched.items():
        changed = w.get("last_changed", "")
        is_recent = bool(changed) and pd.to_datetime(changed) >= recent
        with st.container(border=True):
            st.markdown(f"#### {'🆕 ' if is_recent else ''}[{w.get('label', name)}]({w.get('url', '')})")
            if w.get("hint"):
                st.caption(w["hint"])
            status = "❌ Abruf fehlgeschlagen: " + w.get("error", "") if not w.get("ok", True) else "✅ erreichbar"
            st.markdown(f"{status} · zuletzt geprüft {_de(w.get('last_checked', ''))} · "
                        f"**zuletzt geändert {_de(changed) if changed else 'noch nie (seit ' + _de(w.get('since', '')) + ')'}**")
            if changed and (w.get("added") or w.get("removed")):
                with st.expander("Was sich zuletzt geändert hat"):
                    for a in w.get("added", []):
                        st.markdown(f":green[+ {a}]")
                    for r in w.get("removed", []):
                        st.markdown(f":gray[~~{r}~~]")
            if w.get("lines"):
                with st.expander("Aktueller Text der Seite"):
                    st.text("\n".join(w["lines"][:40]))

# --- Quellen-Status -----------------------------------------------------------
with tab_sources:
    if not runs:
        st.write("Noch keine Läufe.")
    else:
        rows = []
        for name in sorted({n for run in runs for n in run["sources"]}):
            hist = [(run["ts"], run["sources"][name]) for run in runs if name in run["sources"]]
            ts, last = hist[-1]
            last_ok = next((t for t, s in reversed(hist) if s.get("ok")), None)
            rows.append({
                "Quelle": name,
                "Status": "✅ ok" if last.get("ok") else "❌ Fehler",
                "Zuletzt erfolgreich": last_ok,
                "Gefunden": last.get("found"),
                "Passend": last.get("kept"),
                "Neu": last.get("new"),
                "Fehler": last.get("error", ""),
            })
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.caption(f"{len(runs)} Läufe gespeichert. Duplikate im letzten Lauf: {runs[-1].get('duplicates', 0)}")

st.divider()
st.caption("ImmoScout24/Immowelt werden nicht automatisch abgefragt. Links dort bitte in "
           "`data/manual.yaml` eintragen (Formular im Dashboard folgt in Phase 2).")
