"""CLI d'ingestion : ``python -m brvm_scraper --date 2026-07-16 [--out quotes.csv]``."""

from __future__ import annotations

import argparse
import csv
import sys
from datetime import date, datetime
from pathlib import Path

from .boc import BOCUnavailableError, SiteBRVMError, fetch_boc, parse_actions
from .storage import MongoStore, ObjectStore
from .validation import check_coherence

_CSV_HEADER = [
    "date",
    "ticker",
    "nom",
    "cours_precedent",
    "ouverture",
    "cloture",
    "variation_jour_pct",
    "volume",
    "valeur_transigee",
    "cours_reference",
    "variation_annee_pct",
]


def _parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="brvm-ingest",
        description="Ingestion des cotations actions BRVM (Bulletin Officiel de la Cote).",
    )
    parser.add_argument("--date", required=True, type=_parse_date, help="Séance AAAA-MM-JJ")
    parser.add_argument("--out", type=Path, help="Fichier CSV de sortie (optionnel)")
    parser.add_argument(
        "--store",
        action="store_true",
        help="Ranger dans MongoDB (cotations) et MinIO (PDF brut)",
    )
    parser.add_argument(
        "--link",
        action="store_true",
        help="Afficher un lien HTTP temporaire (1 h) vers le PDF du BOC dans MinIO",
    )
    args = parser.parse_args(argv)

    try:
        pdf_bytes = fetch_boc(args.date)
    except BOCUnavailableError as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    except SiteBRVMError as exc:
        print(f"Site de la BRVM indisponible : {exc}", file=sys.stderr)
        return 1
    quotes = parse_actions(pdf_bytes, args.date)

    anomalies = check_coherence(quotes)
    print(f"{len(quotes)} cotations extraites pour {args.date.isoformat()}.")
    print(f"Anomalies de cohérence : {len(anomalies)}")
    for anomaly in anomalies:
        print(f"  [{anomaly.ticker}] {anomaly.detail}")

    if args.out:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(_CSV_HEADER)
            for quote in quotes:
                writer.writerow(
                    [
                        quote.date.isoformat(),
                        quote.ticker,
                        quote.nom,
                        quote.cours_precedent,
                        quote.ouverture,
                        quote.cloture,
                        quote.variation_jour_pct,
                        quote.volume,
                        quote.valeur_transigee,
                        quote.cours_reference,
                        quote.variation_annee_pct,
                    ]
                )
        print(f"-> {args.out}")

    if args.store:
        obj = ObjectStore()
        key = obj.save_boc(args.date, pdf_bytes)
        source = obj.source(key)
        mongo = MongoStore()
        counts = mongo.save_quotes(quotes, source=source)
        total = mongo.count()
        mongo.close()
        print(
            f"MongoDB : {counts['inserted']} insérée(s), {counts['updated']} mise(s) à jour "
            f"(total collection : {total})."
        )
        print(f"MinIO   : {source['uri']}")

    if args.link:
        url = ObjectStore().presigned_url(f"boc/{args.date:%Y%m%d}.pdf")
        print(f"Lien temporaire (1 h) : {url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
