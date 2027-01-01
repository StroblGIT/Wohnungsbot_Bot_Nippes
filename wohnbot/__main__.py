"""CLI: python -m wohnbot run [--dry-run] [--only quelle1,quelle2]"""
from __future__ import annotations

import argparse
import logging
import sys
import traceback

from . import dedup, notify, store, watch
from .config import load_config
from .filter import enrich_from_text, evaluate
from .sources import REGISTRY, Http

log = logging.getLogger("wohnbot")


def run(dry_run: bool = False, only: list[str] | None = None) -> int:
    cfg = load_config()
    crit = cfg["criteria"]
    http = Http(cfg)
    listings = store.load_listings()
    known_ids = set(listings)
    ts = store.now_iso()
    run_info: dict = {"ts": ts, "sources": {}}
    failures = 0

    names = [s for s in cfg.get("sources", []) if not only or s in only]
    for name in names:
        fetch = REGISTRY.get(name)
        if fetch is None:
            log.error("Unbekannte Quelle: %s", name)
            run_info["sources"][name] = {"ok": False, "error": "unbekannte Quelle"}
            failures += 1
            continue
        try:
            raw = fetch(cfg, http)
        except Exception as e:  # eine kaputte Quelle darf den Lauf nicht stoppen
            log.error("Quelle %s fehlgeschlagen: %s", name, e)
            log.debug(traceback.format_exc())
            run_info["sources"][name] = {"ok": False, "error": f"{type(e).__name__}: {e}"[:300]}
            failures += 1
            continue

        kept, rejected = [], []
        for lst in raw:
            enrich_from_text(lst)
            v = evaluate(lst, crit)
            lst.flags = list(dict.fromkeys(lst.flags + v.flags))  # Quellen-Flags behalten
            (kept if v.keep else rejected).append((lst, v))

        log.info("%-22s %3d gefunden, %3d passen", name, len(raw), len(kept))
        if dry_run:
            for lst, v in kept:
                print(f"  + {lst.kind:6} {lst.price or '?':>9} € {lst.sqm or '?':>5} m² "
                      f"{lst.rooms or '?':>3} Zi  {lst.title[:60]}  [{', '.join(v.flags)}]")
            for lst, v in rejected:
                print(f"  - {lst.title[:60]}  ({'; '.join(v.reasons)})")
        new, upd = store.merge(listings, [l for l, _ in kept], name, ts)
        run_info["sources"][name] = {
            "ok": True, "found": len(raw), "kept": len(kept), "new": new, "updated": upd,
        }

    dupes = dedup.mark_duplicates(listings)
    run_info["duplicates"] = dupes
    run_info["active"] = sum(1 for l in listings.values() if l.active and not l.duplicate_of)

    # Änderungswächter (bei --only nur, wenn "watch" genannt ist)
    changes: list[dict] = []
    watch_state = watch.load_state()
    if not only or "watch" in only:
        changes, run_info["watch"] = watch.run(cfg, http, ts, watch_state)
        if dry_run:
            for c in changes:
                print(f"  ~ GEÄNDERT: {c['label']}  +{c['added'][:3]}")

    if dry_run:
        log.info("Dry-run: nichts gespeichert. Aktiv: %d, Duplikate: %d", run_info["active"], dupes)
    else:
        store.save_listings(listings)
        store.append_run(run_info)
        watch.save_state(watch_state)
        log.info("Gespeichert. Aktiv: %d, Duplikate: %d", run_info["active"], dupes)
        # Neu = in diesem Lauf zum ersten Mal gesehen und kein Duplikat einer bekannten Wohnung
        new = [l for lid, l in listings.items()
               if lid not in known_ids and l.active and not l.duplicate_of]
        try:
            notify.send_report(new, changes)
        except Exception as e:  # Mail-Probleme dürfen den Lauf (und den Commit) nicht verhindern
            log.error("E-Mail-Versand fehlgeschlagen: %s", e)

    # Exit-Code 0, solange nicht ALLE Quellen ausgefallen sind
    return 1 if names and failures == len(names) else 0


def main() -> None:
    p = argparse.ArgumentParser(prog="wohnbot")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="Alle Quellen abfragen")
    r.add_argument("--dry-run", action="store_true", help="nichts speichern, Treffer anzeigen")
    r.add_argument("--only", help="kommagetrennte Quellennamen")
    r.add_argument("-v", "--verbose", action="store_true")
    sub.add_parser("mail-test", help="Testmail mit den 3 neuesten Treffern verschicken")
    a = p.parse_args()
    logging.basicConfig(
        level=logging.DEBUG if getattr(a, "verbose", False) else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S",
    )
    if a.cmd == "run":
        sys.exit(run(dry_run=a.dry_run, only=a.only.split(",") if a.only else None))
    if a.cmd == "mail-test":
        if notify.smtp_config() is None:
            log.error("E-Mail nicht konfiguriert: WOHNBOT_SMTP_HOST/_USER/_PASSWORD und WOHNBOT_MAIL_TO fehlen")
            sys.exit(1)
        active = sorted((l for l in store.load_listings().values() if l.active and not l.duplicate_of),
                        key=lambda l: l.first_seen, reverse=True)
        sys.exit(0 if notify.send_new_listings(active[:3], test=True) else 1)


if __name__ == "__main__":
    main()
