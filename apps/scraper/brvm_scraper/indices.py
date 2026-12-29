"""Backfill des indices BRVM (Composite, BRVM-30, sectoriels) dans ``indices_daily``.

Même source que l'historique OHLCV (dépôt public harzat/brvm-data-public). Fournit le marché de
référence pour le **beta** du Safety Score. Réutilise le parseur et le stockage OHLCV.

Usage : ``python -m brvm_scraper.indices``
"""

from __future__ import annotations

import argparse

import requests

from .backfill import GITHUB_RAW, RAW_PREFIX, fetch_github, parse_ohlcv, ranger_serie
from .calendrier import charger_fermetures
from .config import HTTP_HEADERS, HTTP_TIMEOUT_SECONDS
from .storage import MongoStore, ObjectStore

INDICES_COLLECTION = "indices_daily"


def discover_index_codes(session: requests.Session | None = None) -> dict[str, str]:
    """Registre des indices du dépôt : code -> chemin du CSV."""
    sess = session or requests.Session()
    resp = sess.get(
        f"{GITHUB_RAW}/indices/indices_report.json",
        headers=HTTP_HEADERS,
        timeout=HTTP_TIMEOUT_SECONDS,
    )
    resp.raise_for_status()
    return {entry["code"]: f"indices/{entry['fichier']}" for entry in resp.json()["entries"]}


def backfill_indices(store_raw: bool = True, verbose: bool = True) -> dict[str, int]:
    """Télécharge, archive et range les séries d'indices dans ``indices_daily``."""
    session = requests.Session()
    codes = discover_index_codes(session)
    if verbose:
        print(f"{len(codes)} indices : {', '.join(codes)}")

    mongo = MongoStore(collection=INDICES_COLLECTION)
    fermetures = charger_fermetures(mongo.collection.database)
    objects = ObjectStore() if store_raw else None
    total_points = 0
    total_ecartes = 0
    ok_indices = 0

    for code, path in codes.items():
        blob = fetch_github(path, session)
        if blob is None:
            if verbose:
                print(f"  {code} ABSENT", flush=True)
            continue
        source = None
        if objects is not None:
            key = objects.save_object(f"{RAW_PREFIX}/{code}.daily.csv", blob, "text/csv")
            source = objects.source(key)
        bars = parse_ohlcv(blob, code, bas_ouverture_inverses=False)
        if not bars:
            continue
        points, ecartes = ranger_serie(mongo, bars, source, fermetures)
        total_points += points
        total_ecartes += ecartes
        ok_indices += 1
        if verbose:
            print(f"  {code:10s} {points:5d} points, {ecartes} écartés", flush=True)

    total_in_db = mongo.count()
    mongo.close()
    if verbose:
        print(
            f"\n{ok_indices} indices, {total_points} points gardés, {total_ecartes} écartés "
            f"(total {INDICES_COLLECTION} : {total_in_db})."
        )
    return {
        "indices": ok_indices,
        "points": total_points,
        "ecartes": total_ecartes,
        "total": total_in_db,
    }


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="brvm-indices", description="Backfill des indices BRVM dans indices_daily."
    ).parse_args(argv)
    backfill_indices()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
