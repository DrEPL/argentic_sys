"""Backfill de l'historique OHLCV (1998 -> présent) depuis le dépôt public brvm-data-public.

Source validée 147/147 contre le BOC (voir DECISIONS.md). Écrit dans la collection
``ohlcv_daily`` (série temporelle d'analyse), distincte de ``market_data`` (bulletin BOC
quotidien). Le CSV brut de chaque titre est archivé dans MinIO ; chaque barre en garde la
référence de lignage.

Usage : ``python -m brvm_scraper.backfill [--tickers SNTS ...] [--limit N] [--no-raw]``
"""
from __future__ import annotations

import argparse
import csv
import io
from datetime import datetime

import requests
from pydantic import ValidationError

from .config import HTTP_HEADERS, HTTP_TIMEOUT_SECONDS
from .models import DailyBar
from .storage import MongoStore, ObjectStore

GITHUB_RAW = "https://raw.githubusercontent.com/Fredysessie/brvm-data-public/main/data"
OHLCV_COLLECTION = "ohlcv_daily"

# Les 47 titres de la cote (mêmes symboles que le BOC).
TICKERS = [
    "ABJC", "BICB", "BICC", "BNBC", "BOAB", "BOABF", "BOAC", "BOAM", "BOAN", "BOAS",
    "CABC", "CBIBF", "CFAC", "CIEC", "ECOC", "ETIT", "FTSC", "LNBB", "NEIC", "NSBC",
    "NTLC", "ONTBF", "ORAC", "ORGT", "PALC", "PRSC", "SAFC", "SCRC", "SDCC", "SDSC",
    "SEMC", "SGBC", "SHEC", "SIBC", "SICC", "SIVC", "SLBC", "SMBC", "SNTS", "SOGC",
    "SPHC", "STAC", "STBC", "TTLC", "TTLS", "UNLC", "UNXC",
]


def fetch_github_csv(ticker: str, session: requests.Session | None = None) -> bytes | None:
    """Télécharge le CSV OHLCV journalier d'un titre. None si absent."""
    sess = session or requests.Session()
    url = f"{GITHUB_RAW}/{ticker}/{ticker}.daily.csv"
    try:
        resp = sess.get(url, headers=HTTP_HEADERS, timeout=HTTP_TIMEOUT_SECONDS)
    except requests.RequestException:
        return None
    if resp.status_code == 200 and resp.content[:1]:
        return resp.content
    return None


def parse_ohlcv(csv_bytes: bytes, ticker: str) -> list[DailyBar]:
    """Parse un CSV OHLCV (Date,Open,High,Low,Close,Volume) en barres validées.

    Les lignes invalides (date/valeurs illisibles, close <= 0) sont ignorées.
    """
    bars: list[DailyBar] = []
    reader = csv.DictReader(io.StringIO(csv_bytes.decode("utf-8")))
    for row in reader:
        try:
            day = datetime.strptime(row["Date"], "%Y-%m-%d").date()
            bar = DailyBar(
                date=day,
                ticker=ticker,
                open=float(row["Open"]),
                high=float(row["High"]),
                low=float(row["Low"]),
                close=float(row["Close"]),
                volume=float(row["Volume"]),
            )
        except (ValueError, KeyError, ValidationError):
            continue
        bars.append(bar)
    return bars


def backfill(
    tickers: list[str] | None = None,
    store_raw: bool = True,
    verbose: bool = True,
) -> dict[str, int]:
    """Télécharge, archive le CSV brut, parse et upsert dans ohlcv_daily."""
    tickers = tickers or TICKERS
    mongo = MongoStore(collection=OHLCV_COLLECTION)
    objects = ObjectStore() if store_raw else None
    session = requests.Session()
    total_bars = 0
    ok_tickers = 0

    for ticker in tickers:
        blob = fetch_github_csv(ticker, session=session)
        if blob is None:
            if verbose:
                print(f"  {ticker:6s} ABSENT", flush=True)
            continue
        source = None
        if objects is not None:
            key = objects.save_object(f"github/{ticker}.daily.csv", blob, "text/csv")
            source = objects.source(key)
        bars = parse_ohlcv(blob, ticker)
        mongo.save_bars(bars, source=source)
        total_bars += len(bars)
        ok_tickers += 1
        if verbose:
            print(f"  {ticker:6s} {len(bars):5d} barres", flush=True)

    total_in_db = mongo.count()
    mongo.close()
    if verbose:
        print(
            f"\n{ok_tickers} titres, {total_bars} barres ingérées "
            f"(total collection {OHLCV_COLLECTION} : {total_in_db})."
        )
    return {"tickers": ok_tickers, "bars": total_bars, "total": total_in_db}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="brvm-backfill",
        description="Backfill de l'historique OHLCV BRVM (dépôt public) dans MongoDB.",
    )
    parser.add_argument("--tickers", nargs="+", help="Sous-ensemble de tickers (défaut : les 47)")
    parser.add_argument("--limit", type=int, help="Limiter aux N premiers titres (test)")
    parser.add_argument(
        "--no-raw", action="store_true", help="Ne pas archiver les CSV bruts dans MinIO"
    )
    args = parser.parse_args(argv)

    tickers = args.tickers or TICKERS
    if args.limit:
        tickers = tickers[: args.limit]
    backfill(tickers=tickers, store_raw=not args.no_raw)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
