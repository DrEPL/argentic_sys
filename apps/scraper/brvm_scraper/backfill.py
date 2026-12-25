"""Backfill de l'historique OHLCV (2006 -> présent) depuis le dépôt public harzat/brvm-data-public.

Source secondaire du CDC v1.2 (§2.1) : le BOC fait foi en cas d'écart. Écrit dans la collection
``ohlcv_daily`` (série temporelle d'analyse), distincte de ``market_data`` (bulletin BOC
quotidien). Le CSV brut de chaque titre est archivé dans MinIO ; chaque barre en garde la
référence de lignage.

Défauts de la source corrigés à l'ingestion (voir DECISIONS.md) :
- « Plus bas » et « Ouverture » inversés sur les lignes d'actions à variation en point décimal ;
- fractionnements récents non répercutés sur les cours antérieurs (``FRACTIONNEMENTS``).

Usage : ``python -m brvm_scraper.backfill [--tickers SNTS ...] [--limit N] [--no-raw]``
"""
from __future__ import annotations

import argparse
import csv
import io
from datetime import date, datetime

import requests
from pydantic import ValidationError

from .config import HTTP_HEADERS, HTTP_TIMEOUT_SECONDS
from .models import DailyBar
from .storage import MongoStore, ObjectStore

GITHUB_RAW = "https://raw.githubusercontent.com/harzat/brvm-data-public/main"
# Préfixe MinIO distinct de l'ancien dépôt (``github/``), dont les archives sont conservées.
RAW_PREFIX = "github/harzat"
OHLCV_COLLECTION = "ohlcv_daily"

# Fractionnements absents des cours de la source : ticker -> [(date d'effet, ratio)].
# SONATEL 10 pour 1 : avis BRVM, effet au 26/10/2026.
FRACTIONNEMENTS: dict[str, list[tuple[date, int]]] = {
    "SNTS": [(date(2026, 10, 26), 10)],
}


def fetch_github(path: str, session: requests.Session | None = None) -> bytes | None:
    """Télécharge un fichier du dépôt public. None si absent."""
    sess = session or requests.Session()
    try:
        resp = sess.get(
            f"{GITHUB_RAW}/{path}", headers=HTTP_HEADERS, timeout=HTTP_TIMEOUT_SECONDS
        )
    except requests.RequestException:
        return None
    if resp.status_code == 200 and resp.content:
        return resp.content
    return None


def discover_tickers(session: requests.Session | None = None) -> dict[str, str]:
    """Registre des titres cotés du dépôt : ticker -> chemin du CSV (titres radiés exclus)."""
    sess = session or requests.Session()
    resp = sess.get(
        f"{GITHUB_RAW}/actions.json", headers=HTTP_HEADERS, timeout=HTTP_TIMEOUT_SECONDS
    )
    resp.raise_for_status()
    return {
        action["ticker"]: f"{action['csv']}.csv"
        for action in resp.json()["actions"]
        if action.get("actif", True)
    }


def _number(raw: str) -> float:
    """Convertit un nombre de la source (« 1 234,5 » ou « 112.81 ») en float."""
    return float("".join(raw.split()).replace(",", "."))


def parse_ohlcv(
    csv_bytes: bytes, ticker: str, bas_ouverture_inverses: bool = True
) -> list[DailyBar]:
    """Parse un CSV du dépôt (Date;Clôture;Plus bas;Plus haut;Ouverture;...) en barres validées.

    ``bas_ouverture_inverses`` : corrige l'inversion des colonnes « Plus bas » et
    « Ouverture » des actions. À désactiver pour les indices, qui n'ont pas ce défaut.
    Les lignes illisibles, ou dont l'ouverture ou la clôture sort de la fourchette
    haut-bas, sont ignorées.
    """
    bars: list[DailyBar] = []
    reader = csv.DictReader(io.StringIO(csv_bytes.decode("utf-8-sig")), delimiter=";")
    for row in reader:
        try:
            low, open_ = _number(row["Plus bas"]), _number(row["Ouverture"])
            if bas_ouverture_inverses and "." in row["Variation %"]:
                low, open_ = open_, low
            volume = row["Volume Titres"].strip()
            bar = DailyBar(
                date=datetime.strptime(row["Date"], "%d/%m/%Y").date(),
                ticker=ticker,
                open=open_,
                high=_number(row["Plus haut"]),
                low=low,
                close=_number(row["Clôture"]),
                volume=_number(volume) if volume not in ("", "-") else 0.0,
            )
        except (ValueError, KeyError, AttributeError, TypeError, ValidationError):
            continue
        if bar.low <= min(bar.open, bar.close) and max(bar.open, bar.close) <= bar.high:
            bars.append(bar)
    return bars


def ajuster_fractionnements(bars: list[DailyBar]) -> list[DailyBar]:
    """Ramène les cours antérieurs à un fractionnement à l'échelle actuelle du titre.

    L'ajustement n'est appliqué que si la rupture de cours est visible à la date d'effet :
    si la source corrige un jour son historique, il ne sera pas ajusté deux fois.
    """
    bars = sorted(bars, key=lambda b: b.date)
    for effet, ratio in FRACTIONNEMENTS.get(bars[0].ticker, []) if bars else []:
        avant = [b for b in bars if b.date < effet]
        apres = [b for b in bars if b.date >= effet]
        if not avant or not apres or avant[-1].close / apres[0].close < ratio / 2:
            continue
        bars = [
            b.model_copy(
                update={
                    "open": b.open / ratio,
                    "high": b.high / ratio,
                    "low": b.low / ratio,
                    "close": b.close / ratio,
                    "volume": b.volume * ratio,
                }
            )
            for b in avant
        ] + apres
    return bars


def backfill(
    tickers: list[str] | None = None,
    limit: int | None = None,
    store_raw: bool = True,
    verbose: bool = True,
) -> dict[str, int]:
    """Télécharge, archive le CSV brut, parse, ajuste et remplace la série dans ohlcv_daily."""
    session = requests.Session()
    registre = discover_tickers(session)
    selection = (tickers or sorted(registre))[:limit]
    mongo = MongoStore(collection=OHLCV_COLLECTION)
    objects = ObjectStore() if store_raw else None
    total_bars = 0
    ok_tickers = 0

    for ticker in selection:
        path = registre.get(ticker)
        blob = fetch_github(path, session) if path else None
        if blob is None:
            if verbose:
                print(f"  {ticker:6s} ABSENT", flush=True)
            continue
        source = None
        if objects is not None:
            key = objects.save_object(f"{RAW_PREFIX}/{ticker}.daily.csv", blob, "text/csv")
            source = objects.source(key)
        bars = ajuster_fractionnements(parse_ohlcv(blob, ticker))
        mongo.save_bars(bars, source=source)
        obsoletes = mongo.delete_stale_bars(bars)
        total_bars += len(bars)
        ok_tickers += 1
        if verbose:
            print(f"  {ticker:6s} {len(bars):5d} barres, {obsoletes} obsolètes", flush=True)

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
    parser.add_argument("--tickers", nargs="+", help="Sous-ensemble de tickers (défaut : tous)")
    parser.add_argument("--limit", type=int, help="Limiter aux N premiers titres (test)")
    parser.add_argument(
        "--no-raw", action="store_true", help="Ne pas archiver les CSV bruts dans MinIO"
    )
    args = parser.parse_args(argv)

    backfill(tickers=args.tickers, limit=args.limit, store_raw=not args.no_raw)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
