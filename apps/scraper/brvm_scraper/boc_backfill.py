"""Backfill historique des Bulletins Officiels de la Cote (BOC) dans ``market_data``.

Le BOC n'est disponible qu'à partir de ~2018 (voir docs/spikes/RAPPORT_SPIKE.md). Pour chaque
séance : télécharge le PDF (respecte le Crawl-delay + cache disque), l'archive dans MinIO,
parse les cotations et upsert dans ``market_data`` avec la référence de lignage. Les dividendes
annoncés vont dans ``dividends``.

⚠️ Un backfill complet (2018 -> présent, ~2000 séances × 10 s de Crawl-delay) prend ~5-6 h.

Usage : ``python -m brvm_scraper.boc_backfill --from 2026-06-22 --to 2026-07-21``
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta

from .boc import BOCUnavailableError, SiteBRVMError, fetch_boc, lire_operations, parse_actions
from .dividendes import noter_operations
from .storage import MongoStore, ObjectStore


def _parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def boc_backfill(start: date, end: date, verbose: bool = True) -> dict[str, int]:
    """Backfill des BOC entre ``start`` et ``end`` (inclus).

    Retourne {sessions, quotes, missing}.
    """
    mongo = MongoStore()  # collection market_data
    objects = ObjectStore()
    sessions = quotes_total = missing = 0
    day = start
    while day <= end:
        if day.weekday() < 5:  # BRVM : pas de séance le week-end
            try:
                pdf = fetch_boc(day)
            except (BOCUnavailableError, SiteBRVMError) as exc:
                missing += 1
                if verbose:
                    print(f"  {day} ABSENT : {exc}", flush=True)
                day += timedelta(days=1)
                continue
            quotes = parse_actions(pdf, day)
            key = objects.save_boc(day, pdf)
            mongo.save_quotes(quotes, source=objects.source(key))
            seance = datetime(day.year, day.month, day.day)
            noter_operations(mongo.collection.database, lire_operations(pdf), seance)
            sessions += 1
            quotes_total += len(quotes)
            if verbose:
                print(f"  {day} {len(quotes):3d} cotations", flush=True)
        day += timedelta(days=1)

    total = mongo.count()
    mongo.close()
    if verbose:
        print(
            f"\n{sessions} séances, {quotes_total} cotations "
            f"(total market_data : {total}). Absentes : {missing}."
        )
    return {"sessions": sessions, "quotes": quotes_total, "missing": missing}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="brvm-boc-backfill",
        description="Backfill historique des bulletins BOC dans market_data.",
    )
    parser.add_argument("--from", dest="start", required=True, type=_parse_date, help="AAAA-MM-JJ")
    parser.add_argument("--to", dest="end", required=True, type=_parse_date, help="AAAA-MM-JJ")
    args = parser.parse_args(argv)
    boc_backfill(args.start, args.end)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
