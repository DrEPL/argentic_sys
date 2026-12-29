"""Backfill de l'historique OHLCV (2006 -> présent) depuis le dépôt public harzat/brvm-data-public.

Source secondaire du CDC v1.2 (§2.1) : le BOC fait foi en cas d'écart. Écrit dans la collection
``ohlcv_daily`` (série temporelle d'analyse), distincte de ``market_data`` (bulletin BOC
quotidien). Le CSV brut de chaque titre est archivé dans MinIO ; chaque barre en garde la
référence de lignage.

Défauts de la source corrigés à l'ingestion (voir DECISIONS.md) :
- « Plus bas » et « Ouverture » inversés sur les lignes d'actions à variation en point décimal ;
- opérations sur titre que la source n'a pas répercutées sur les cours ou les volumes antérieurs,
  d'après les avis de la BRVM (``operations.py``) ;
- séances répétées un jour férié, cours hors fourchette et pointes isolées : barres écartées et
  journalisées dans ``lignes_ecartees`` (``validation.py``, ``calendrier.py``).
Les avis doivent être chargés avant : ils donnent les opérations et les jours fériés.

Usage : ``python -m brvm_scraper.backfill [--tickers SNTS ...] [--limit N] [--no-raw]``
"""

from __future__ import annotations

import argparse
import csv
import io
import logging
from datetime import date as Date
from datetime import datetime
from typing import Any

import requests
from pydantic import ValidationError
from pymongo import ASCENDING, DESCENDING
from pymongo.database import Database

from .calendrier import charger_fermetures, est_ferme
from .config import HTTP_HEADERS, HTTP_TIMEOUT_SECONDS
from .models import DailyBar
from .operations import (
    LIMITE_SEANCE,
    Operation,
    ajuster,
    appliquer,
    charger_operations,
    explique,
)
from .storage import DU_BOC, MongoStore, ObjectStore
from .validation import ecarter, journaliser_rejets

logger = logging.getLogger(__name__)

GITHUB_RAW = "https://raw.githubusercontent.com/harzat/brvm-data-public/main"
# Préfixe MinIO distinct de l'ancien dépôt (``github/``), dont les archives sont conservées.
RAW_PREFIX = "github/harzat"
OHLCV_COLLECTION = "ohlcv_daily"


def fetch_github(path: str, session: requests.Session | None = None) -> bytes | None:
    """Télécharge un fichier du dépôt public. None si absent."""
    sess = session or requests.Session()
    try:
        resp = sess.get(f"{GITHUB_RAW}/{path}", headers=HTTP_HEADERS, timeout=HTTP_TIMEOUT_SECONDS)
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
    Les lignes illisibles sont ignorées, avec un avertissement.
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
            logger.warning("%s : ligne illisible, ignorée : %s", ticker, row)
            continue
        bars.append(bar)
    return bars


def _raccorder(db: Database, bars: list[DailyBar], operations: list[Operation]) -> None:
    """Ajuste les barres antérieures à la source si une opération les sépare de sa première séance.

    Elles viennent de l'ancien dépôt et ne sont pas remplacées par le backfill.
    """
    premiere = bars[0]
    debut = datetime(premiere.date.year, premiere.date.month, premiere.date.day)
    ancienne = db[OHLCV_COLLECTION].find_one(
        {"ticker": premiere.ticker, "date": {"$lt": debut}}, sort=[("date", DESCENDING)]
    )
    if ancienne is None:
        return
    saut = premiere.close / ancienne["close"]
    for operation in operations:
        if explique(saut, operation.facteur, LIMITE_SEANCE):
            appliquer(db, premiere.ticker, operation, debut)
            return


def ranger_serie(
    mongo: MongoStore, bars: list[DailyBar], source: dict[str, Any] | None, fermetures: set[Date]
) -> tuple[int, int]:
    """Remplace la série d'un titre ou d'un indice, sans ses barres douteuses.

    Les barres du BOC, qui fait foi, sont gardées. Celles d'avant la première séance de la source,
    venues de l'ancien dépôt, le sont aussi si elles passent les mêmes contrôles
    (``validation.ecarter``). Retourne le nombre de barres gardées et le nombre d'écartées.
    """
    ticker, debut = bars[0].ticker, bars[0].date
    avant = {"$lt": datetime(debut.year, debut.month, debut.day)}
    filtre = {"ticker": ticker, "date": avant, "$nor": [DU_BOC]}
    docs = list(mongo.collection.find(filtre, sort=[("date", ASCENDING)]))
    anciennes = [DailyBar.model_validate(d | {"date": d["date"].date()}) for d in docs]
    sources = {b.date: source for b in bars} | {d["date"].date(): d.get("source") for d in docs}

    gardees, rejets = ecarter(anciennes + bars, lambda jour: est_ferme(jour, fermetures))
    journaliser_rejets(mongo.collection.database, rejets, sources)
    du_boc = {d.date() for d in mongo.collection.distinct("date", {"ticker": ticker, **DU_BOC})}
    nouvelles = [b for b in gardees if b.date >= debut and b.date not in du_boc]
    mongo.save_bars(nouvelles, source=source)
    mongo.delete_stale_bars(gardees)
    return len(gardees), len(rejets)


def backfill(
    tickers: list[str] | None = None,
    limit: int | None = None,
    store_raw: bool = True,
    verbose: bool = True,
) -> dict[str, int]:
    """Télécharge, archive le CSV brut, parse, ajuste et range la série dans ohlcv_daily."""
    session = requests.Session()
    registre = discover_tickers(session)
    selection = (tickers or sorted(registre))[:limit]
    mongo = MongoStore(collection=OHLCV_COLLECTION)
    db = mongo.collection.database
    operations = charger_operations(db)
    fermetures = charger_fermetures(db)
    objects = ObjectStore() if store_raw else None
    total_bars = 0
    total_ecartees = 0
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
        bars = ajuster(parse_ohlcv(blob, ticker), operations.get(ticker, []))
        if not bars:
            continue
        _raccorder(db, bars, operations.get(ticker, []))
        gardees, ecartees = ranger_serie(mongo, bars, source, fermetures)
        total_bars += gardees
        total_ecartees += ecartees
        ok_tickers += 1
        if verbose:
            print(f"  {ticker:6s} {gardees:5d} barres, {ecartees} écartées", flush=True)

    total_in_db = mongo.count()
    mongo.close()
    if verbose:
        print(
            f"\n{ok_tickers} titres, {total_bars} barres gardées, {total_ecartees} écartées "
            f"(total collection {OHLCV_COLLECTION} : {total_in_db})."
        )
    return {
        "tickers": ok_tickers,
        "bars": total_bars,
        "ecartees": total_ecartees,
        "total": total_in_db,
    }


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
