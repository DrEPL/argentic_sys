"""Backfill des indices BRVM (Composite, BRVM-30, sectoriels) dans ``indices_daily``.

Même source que l'historique OHLCV (dépôt public brvm-data-public). Fournit le marché de
référence pour le **beta** du Safety Score. Réutilise le parseur et le stockage OHLCV.

Usage : ``python -m brvm_scraper.indices``
"""
from __future__ import annotations

import argparse

import requests

from .backfill import fetch_github_csv, parse_ohlcv
from .config import HTTP_HEADERS, HTTP_TIMEOUT_SECONDS
from .storage import MongoStore, ObjectStore

INDICES_COLLECTION = "indices_daily"
GITHUB_API = "https://api.github.com/repos/Fredysessie/brvm-data-public/contents/data"


def discover_index_codes(session: requests.Session | None = None) -> list[str]:
    """Liste les codes d'indices (dossiers ``BRVM*``) du dépôt via l'API GitHub."""
    sess = session or requests.Session()
    headers = {**HTTP_HEADERS, "Accept": "application/vnd.github+json"}
    resp = sess.get(GITHUB_API, headers=headers, timeout=HTTP_TIMEOUT_SECONDS)
    resp.raise_for_status()
    return sorted(
        item["name"]
        for item in resp.json()
        if item.get("type") == "dir" and item["name"].startswith("BRVM")
    )


def backfill_indices(store_raw: bool = True, verbose: bool = True) -> dict[str, int]:
    """Télécharge, archive et upsert les séries d'indices dans ``indices_daily``."""
    session = requests.Session()
    codes = discover_index_codes(session)
    if verbose:
        print(f"{len(codes)} indices : {', '.join(codes)}")

    mongo = MongoStore(collection=INDICES_COLLECTION)
    objects = ObjectStore() if store_raw else None
    total_points = 0
    ok_indices = 0

    for code in codes:
        blob = fetch_github_csv(code, session)
        if blob is None:
            if verbose:
                print(f"  {code} ABSENT", flush=True)
            continue
        source = None
        if objects is not None:
            key = objects.save_object(f"github/{code}.daily.csv", blob, "text/csv")
            source = objects.source(key)
        bars = parse_ohlcv(blob, code)
        mongo.save_bars(bars, source=source)
        total_points += len(bars)
        ok_indices += 1
        if verbose:
            print(f"  {code:10s} {len(bars):5d} points", flush=True)

    total_in_db = mongo.count()
    mongo.close()
    if verbose:
        print(
            f"\n{ok_indices} indices, {total_points} points "
            f"(total {INDICES_COLLECTION} : {total_in_db})."
        )
    return {"indices": ok_indices, "points": total_points, "total": total_in_db}


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="brvm-indices", description="Backfill des indices BRVM dans indices_daily."
    ).parse_args(argv)
    backfill_indices()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
