# Wohnungs-Bot Köln-Nippes

Sucht täglich mehrere Quellen nach Wohnungen in Köln-Nippes ab (2–4 Zimmer, ab 70 m², Miete bis 2.300 € warm oder Kauf bis 700.000 €, Balkon/Garten Pflicht). Die Treffer landen in `data/listings.json` und werden in einem Streamlit-Dashboard angezeigt.

```
GitHub Actions (täglich) → python -m wohnbot run → data/listings.json → Streamlit-Dashboard
```

## Lokal benutzen

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python -m pytest                 # Tests
.\.venv\Scripts\python -m wohnbot run --dry-run  # Probelauf, speichert nichts
.\.venv\Scripts\python -m wohnbot run --only manual
.\.venv\Scripts\streamlit run app.py             # Dashboard auf http://localhost:8501
```

## Suchkriterien ändern
Alles steht in [`config.yaml`](config.yaml): Preise, m², Zimmer, Stadtteil/PLZ, Muss-Kriterien, Pluspunkte und aktive Quellen.
Muss-Kriterien greifen nur, wenn die Quelle die Angabe sicher liefert. Unbekannte Werte führen nicht zum Ausschluss, sondern zu einem grauen Hinweis im Dashboard (z. B. „Balkon?“).

## Quellen (Stand 2027-01-01)

| Quelle | Was | Technik |
|---|---|---|
| `manual` | eure eigenen Links, z. B. von ImmoScout24 (`data/manual.yaml`) | Datei |
| `ksk` | KSK-Immobilien (Makler der Kreissparkasse Köln), Kauf und Miete | offene WordPress-JSON-API |
| `sparkasse` | immobilien.sparkasse.de, 2-km-Umkreis um Nippes; enthält auch immowelt-Kooperationsangebote | JSON in der Seite |
| `engelvoelkers` | Engel & Völkers, eigene Nippes-Seite (nur Kauf) | JSON in der Seite |
| `vonpoll` | Von Poll Köln, Kauf und Miete | HTML |
| `roehricht`, `cityhouse` | Röhricht und Cityhouse Immobilien | onOffice-Plugin (gemeinsamer Adapter `onoffice.py`; weitere onOffice-Makler dort in `BROKERS` ergänzen) |
| `kampmeyer` | KAMPMEYER Köln/Bonn | REST-Liste + Detailseiten (einmalig, im `data/detail_cache.json` gemerkt) |
| `citak` | CITAK Immobilien (Büro in Nippes), Kauf | HTML |
| `apartmentsb2b` | Apartments B2B, möbliert auf Zeit, Nippes-Seite | HTML |
| `zeitwohnen` | zeitwohnen.de, möbliert auf Zeit, ganz Köln (PLZ von der Detailseite) | HTML |
| `ohnemakler` | Ohne-Makler.net Köln (private Anbieter) | HTML |
| `gag` | GAG (städtische Wohnungsgesellschaft), Miete | HTML |
| `zvg` | Zwangsversteigerungen beim Amtsgericht Köln (nur die Liste; Detailseiten sind per robots.txt gesperrt). Seit 23.12.2026 Timeout aus GitHub Actions | Formular-POST |
| `wvm` | WvM Gruppe (Bauträger, provisionsfrei), u. a. Neubau „Das Tälchen“, Neusser Str. 367 | HTML + Detailseiten für Karten ohne Stadtteil |
| `cloudberry` | Cloudberry, Neubau „TRIO am Nordpark“, Kretzerstr. 9 (Erbbaurecht, Bezug 2028) | JS-Array `allObjects` in der Seite |
| `phoenix_neubau` | Phönix Handelshaus, Neubau „Neues in Nippes“, Knechtstedener Str. (vermutlich dasselbe Projekt wie neubau-nippes.de) | Projektseite (Elementor) |
| `phoenix`, `bpimmobilien` | Phönix Handelshaus und BP Immobilien (Böhm & Plaßmann) | onOffice-Plugin; BP blättert über `/page/N/`, Referenzen und verkaufte Objekte werden übersprungen |
| `cakan` | Cakan Immobilien (Büro in Nippes) | onOffice-Smartsite + Exposés (max. 30 pro Lauf) |
| `vonovia` | Vonovia, Miete und Verkauf (Verkauf meist vermietete Wohnungen) | Such-API von vonovia.de (Token ohne Login) + Exposés; nur Eckdaten, keine Texte/Bilder |
| `immobiliende` | immobilien.de, Köln-Listen (überschneidet sich stark mit Ohne-Makler) | ld+json in der Seite; Cloudflare kann GitHub Actions mit 403 sperren, das wird nicht umgangen |

**Bewusst nicht dabei:**
- ImmoScout24, Immowelt und Kleinanzeigen: Ihre Nutzungsbedingungen verbieten Scraper.
- S-Immobilienpartner (Sparkasse KölnBonn) und Rudkowski & Hag: Bot-Sperre („Sicherheitscheck“), wird nicht umgangen. S-Immobilienpartner ist teilweise über `sparkasse` abgedeckt.
- Philipp Weiß Immobilien: keine eigene Angebotsliste; die Angebote erscheinen im Sparkassen-Portal.
- FALC Köln, Schmidt Immobilien Köln: keine funktionierende Webseite gefunden.
- Volksbank Köln Bonn, PlanetHome (beide über Wohnglück), immobilie1.de, McMakler, neubaukompass.de, Wunderflats, markt.de: Nutzungsbedingungen verbieten automatisierte Abfragen. Dahler: nur JavaScript, robots.txt sperrt die API.
- Greif & Contzen (fast nur Gewerbe, Filter per robots.txt gesperrt), Höppner (robots.txt sperrt alle Bots), meinestadt.de, RE/MAX, regionalimmobilien24 (Bot-Sperren).
- LEG, Aachener SWG, Vivawest: kein Bestand im Stadtteil Nippes.
- Kölner Wohnungsgenossenschaft, Baugelast, Antoniter: veröffentlichen nur über ImmoScout24.
- Erbbauverein: veröffentlicht keine Angebote online, nur Anfrage per Mail an vermietung@erbbauverein.de.

**Änderungswächter** (`watch:` in `config.yaml`, Modul `wohnbot/watch.py`): Für Seiten ohne einzelne Angebote merkt sich der Bot den Text und meldet Änderungen per Mail und im Dashboard-Reiter „Beobachtete Seiten“. Der erste Abruf legt nur den Vergleichsstand an.
- GWG zu Köln eG (162 Wohnungen in Nippes), DIE EHRENFELDER eG, Neubau Knechtstedener Str. 24–26 (neubau-nippes.de), Rhein-Immobilien (aufgeteilte Häuser in Nippes).

**Selbst erledigen (Wartelisten):**
- GWG zu Köln eG: Mitglied werden und als Mietinteressent registrieren (Anteile ca. 2.000 € für 65 m², zurück beim Austritt, plus 100 € Eintritt): https://www.gwgzukoeln.de/mietangebote/mitgliedschaft.html
- DIE EHRENFELDER eG: Mitgliedschaft erfragen: https://www.die-ehrenfelder.de/wohnungen/aktuelle-angebote
- Mieterschutz eG: derzeit Aufnahmestopp.

**Duplikate:** Dieselbe Wohnung auf mehreren Quellen wird zusammengelegt (m² ±1,5, Preis ±3 %, gleiche Zimmerzahl und PLZ). Bei Neubauten mit vielen ähnlichen Wohnungen gilt: pro Quelle höchstens ein Duplikat je Wohnung, und ein exakt gleicher Preis hat Vorrang. Die sichtbare Anzeige übernimmt Adresse, Merkmale und die Hinweise „Erbbaurecht“, „vermietet“ und „provisionsfrei“ von ihren Duplikaten.

**Annahmen:**
- Bei KSK, Von Poll und Ohne-Makler gilt der Mietpreis als Kaltmiete. Die Warmmiete wird mit 3,50 €/m² Nebenkosten geschätzt und im Dashboard als „warm geschätzt“ markiert.
- Bei möblierten Wohnungen auf Zeit (Apartments B2B, Zeitwohnen) ist der Preis eine Pauschalmiete inklusive Nebenkosten. Sie wird wie eine Warmmiete behandelt und im Dashboard als „möbliert auf Zeit“ markiert.
- Wenn das Sparkassen-Portal nur Koordinaten liefert, wird Nippes über ein grobes Rechteck bestimmt (`wohnbot/geo.py`). Solche Treffer heißen im Dashboard „Lage per Koordinaten“.

## ImmoScout24 / Immowelt
Diese Portale werden **nicht automatisch abgefragt**: Ihre Nutzungsbedingungen verbieten das, und sie blocken Bots. Stattdessen:
1. Dort einen Suchauftrag mit Push-Benachrichtigung anlegen.
2. Interessante Anzeigen in [`data/manual.yaml`](data/manual.yaml) eintragen. Sie erscheinen dann beim nächsten Lauf im Dashboard.

## Einrichtung in der Cloud (einmalig)

1. **Privates GitHub-Repo anlegen**, z. B. `wohnungsbot-nippes`, und diesen Ordner pushen:
   ```powershell
   git init -b main
   git add .
   git commit -m "Wohnungs-Bot: Grundgerüst"
   git remote add origin https://github.com/<DEIN-NAME>/wohnungsbot-nippes.git
   git push -u origin main
   ```
2. **GitHub Actions** läuft automatisch über [`.github/workflows/scrape.yml`](.github/workflows/scrape.yml), täglich um 06:15 UTC. Zum Testen: *Actions → Wohnungssuche → Run workflow*. Unter *Settings → Actions → General → Workflow permissions* muss „Read and write“ aktiv sein, damit der Bot die Daten committen darf.
3. **Dashboard**: Auf [share.streamlit.io](https://share.streamlit.io) mit GitHub anmelden, *Create app* wählen, das Repo und den Branch `main` auswählen und als Datei `app.py` angeben. Unter *Settings → Sharing* den Zugriff auf eure E-Mail-Adressen beschränken. Das Dashboard aktualisiert sich nach jedem Bot-Commit von selbst.

## Mail bei neuen Wohnungen

Findet ein Lauf neue passende Wohnungen (keine Duplikate), schickt der Bot eine Mail mit Titel, Preis, m², Zimmern und Link. Ohne neue Treffer kommt keine Mail. Schlägt der Versand fehl, läuft die Suche trotzdem weiter, der Fehler steht dann im Log.

Zugangsdaten unter *Settings → Secrets and variables → Actions → Secrets → New repository secret* eintragen:

| Secret | Beispiel (GMX) | Hinweis |
|---|---|---|
| `WOHNBOT_SMTP_HOST` | `mail.gmx.net` | Gmail: `smtp.gmail.com`, web.de: `smtp.web.de` |
| `WOHNBOT_SMTP_PORT` | `587` | optional, Standard ist 587 (STARTTLS); 465 = SSL |
| `WOHNBOT_SMTP_USER` | `eure-adresse@gmx.de` | wird auch als Absender benutzt |
| `WOHNBOT_SMTP_PASSWORD` | … | Gmail: App-Passwort (braucht 2-Faktor), GMX/web.de: Postfach-Passwort, SMTP in den Einstellungen freischalten |
| `WOHNBOT_MAIL_TO` | `a@example.org, b@example.org` | ein oder mehrere Empfänger, durch Komma getrennt |

Optional unter *Variables* (nicht Secrets): `WOHNBOT_DASHBOARD_URL` mit der Streamlit-Adresse, dann enthält die Mail einen Link zum Dashboard.

**Testen:** *Actions → Wohnungssuche → Run workflow*, Häkchen bei „Nur Testmail schicken“ setzen. Es kommt eine Mail mit `[TEST]` im Betreff und den drei neuesten Angeboten. Lokal geht dasselbe mit `python -m wohnbot mail-test`, wenn die Variablen gesetzt sind.

## Aufbau

| Datei | Zweck |
|---|---|
| `wohnbot/models.py` | Datenmodell `Listing` |
| `wohnbot/filter.py` | Kriterien prüfen, Merkmale aus Text ableiten (Balkon, Aufzug, WBS …), Pluspunkte |
| `wohnbot/store.py` | JSON-Speicher, `first_seen`/`last_seen`, offline gegangene Anzeigen |
| `wohnbot/dedup.py` | dieselbe Wohnung auf mehreren Quellen erkennen |
| `wohnbot/sources/` | ein Adapter pro Quelle, registriert per `@register("name")` |
| `app.py` | Streamlit-Dashboard |

### Neue Quelle hinzufügen
1. `wohnbot/sources/<name>.py` mit einer Funktion `@register("<name>") def fetch(cfg, http) -> list[Listing]` anlegen und alle Seiten über `http.get()` laden (Pause zwischen Anfragen, robots.txt).
2. In `wohnbot/sources/__init__.py` importieren und in `config.yaml` unter `sources` eintragen.
3. Eine HTML-Beispielseite unter `tests/fixtures/` ablegen und einen Parser-Test schreiben.

## Fahrplan
- [x] Phase 0: Kriterien
- [x] Phase 1: Grundgerüst, Filter, Speicher, Duplikate, Dashboard, Workflow
- [x] Phase 1: 7 automatische Quellen (siehe oben)
- [ ] Phase 2: JS-Seiten (Volksbank/VR, Dahler, Vonovia) mit Playwright, Status und Notizen im Dashboard, „Link hinzufügen“-Formular
- [ ] Phase 3 (optional): LLM-Extraktion für uneinheitliche Makler-Seiten, Push bei Top-Treffern
