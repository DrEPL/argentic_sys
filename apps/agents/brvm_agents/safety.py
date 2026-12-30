"""Safety Score BRVM — Agent Risk Manager (CDC §2.2.3).

Note sur 100 par titre (100 = plus sûr), combinant volatilité, ratio de Sharpe, VaR,
max drawdown, liquidité et beta, à partir de l'historique OHLCV (``ohlcv_daily``) et de
l'indice de marché (``indices_daily`` : BRVM Composite). Chaque métrique est convertie en
sous-score transverse 0-100, puis pondérée.

Approximations v0 (voir DECISIONS.md) :
- Liquidité : valeur échangée médiane (volume × cours) — proxy, faute de flottant complet.
- Beta : contre le BRVM Composite (BRVMC).
- Sentiment (5 % au CDC) : différé → pondérations renormalisées sur les 6 métriques.

Usage : ``python -m brvm_agents.safety``
"""

from __future__ import annotations

import argparse
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd
from brvm_scraper.horodatage import ecrire
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database

from .config import MONGO_DB, MONGO_URI, RISK_FREE_ANNUAL, TRADING_DAYS

MARKET_INDEX = "BRVMC"
WINDOW = TRADING_DAYS  # fenêtre glissante 1 an
MIN_OBS = 60

# Pondérations CDC §2.2.3 (sentiment différé) — renormalisées sur la somme.
WEIGHTS = {
    "volatilite": 20,
    "sharpe": 20,
    "var95": 15,
    "max_drawdown": 15,
    "liquidite": 15,
    "beta": 10,
}
# True = plus grand est plus sûr ; False = plus petit est plus sûr.
HIGHER_IS_SAFER = {
    "volatilite": False,
    "sharpe": True,
    "var95": False,
    "max_drawdown": False,
    "liquidite": True,
    "beta": False,
}


def _series(
    db: Database, collection: str, code: str, seance: datetime | None = None
) -> pd.DataFrame:
    query: dict[str, Any] = {"ticker": code}
    if seance is not None:
        query["date"] = {"$lte": seance}
    cursor = (
        db[collection]
        .find(query, {"_id": 0, "date": 1, "close": 1, "volume": 1})
        .sort("date", ASCENDING)
    )
    return pd.DataFrame(list(cursor), columns=["date", "close", "volume"])


def _log_returns(close: pd.Series) -> pd.Series:
    return pd.Series(np.log(close / close.shift(1))).dropna()


def derniere_seance(db: Database) -> datetime:
    """Date de la dernière séance ayant des cours d'actions.

    La série d'indices ne suffit pas : la source y met parfois un point un jour férié.
    """
    doc = db["ohlcv_daily"].find_one(sort=[("date", DESCENDING)])
    if doc is None:
        raise RuntimeError("Aucun cours dans ohlcv_daily : lancer le backfill.")
    return doc["date"]


def compute_metrics(db: Database, seance: datetime | None = None) -> pd.DataFrame:
    """Métriques de risque brutes par titre, sur la fenêtre glissante (252 séances).

    Avec ``seance``, l'historique s'arrête à cette date et les titres sans cours ce jour-là
    (suspension, ligne écartée par la collecte) sont exclus du classement.
    """
    market = _series(db, "indices_daily", MARKET_INDEX, seance).set_index("date")
    market_ret = _log_returns(market["close"])

    rows: list[dict[str, Any]] = []
    for ticker in db["ohlcv_daily"].distinct("ticker"):
        df = _series(db, "ohlcv_daily", ticker, seance).set_index("date")
        if len(df) < MIN_OBS or (seance is not None and df.index[-1] != seance):
            continue
        ret = _log_returns(df["close"]).tail(WINDOW)
        if len(ret) < MIN_OBS:
            continue

        vol = float(ret.std() * np.sqrt(TRADING_DAYS))
        sharpe = float((ret.mean() * TRADING_DAYS - RISK_FREE_ANNUAL) / vol) if vol > 0 else 0.0
        var95 = float(-np.percentile(ret, 5))
        prices = df["close"].tail(WINDOW)
        max_dd = float(-(prices / prices.cummax() - 1).min())
        liquidite = float((df["close"] * df["volume"]).tail(WINDOW).median())

        pair = pd.concat([ret, market_ret], axis=1, join="inner").dropna()
        pair.columns = ["titre", "marche"]
        if len(pair) > 30 and pair["marche"].var() > 0:
            beta: float = float(pair["titre"].cov(pair["marche"]) / pair["marche"].var())
        else:
            beta = float("nan")

        rows.append(
            {
                "ticker": ticker,
                "volatilite": vol,
                "sharpe": sharpe,
                "var95": var95,
                "max_drawdown": max_dd,
                "liquidite": liquidite,
                "beta": beta,
            }
        )
    if not rows:
        raise RuntimeError("Aucun titre n'a assez d'historique pour un Safety Score.")
    return pd.DataFrame(rows).set_index("ticker")


def safety_scores(metrics: pd.DataFrame) -> pd.DataFrame:
    """Convertit les métriques en sous-scores 0-100 transverses, puis en Safety Score."""
    scored = metrics.copy()
    total_weight = sum(WEIGHTS.values())
    contributions = pd.DataFrame(index=metrics.index)
    for metric, weight in WEIGHTS.items():
        percentile = metrics[metric].rank(pct=True)
        if not HIGHER_IS_SAFER[metric]:
            percentile = 1 - percentile
        sub = (percentile * 100).fillna(50.0)  # NaN (ex. beta absent) -> neutre
        scored[f"sub_{metric}"] = sub
        contributions[metric] = sub * weight
    scored["safety_score"] = (contributions.sum(axis=1) / total_weight).round(1)
    return scored.sort_values("safety_score", ascending=False)


def store_scores(db: Database, scored: pd.DataFrame, as_of: datetime) -> int:
    """Upsert des scores dans ``risk_scores`` (clé ticker+date)."""
    collection = db["risk_scores"]
    collection.create_index([("ticker", ASCENDING), ("date", ASCENDING)], unique=True)
    ops = []
    for ticker, row in scored.iterrows():
        # Arrondi : d'une machine à l'autre, les dernières décimales du calcul diffèrent.
        doc: dict[str, Any] = {
            str(key): (round(float(val), 6) if pd.notna(val) else None) for key, val in row.items()
        }
        doc["ticker"] = ticker
        doc["date"] = as_of
        ops.append(ecrire({"ticker": ticker, "date": as_of}, doc))
    if ops:
        collection.bulk_write(ops)
    return len(ops)


def noter_et_stocker(db: Database, seance: datetime) -> pd.DataFrame:
    """Calcule et range le Safety Score d'une séance (clé titre + date de séance)."""
    scored = safety_scores(compute_metrics(db, seance))
    store_scores(db, scored, seance)
    return scored


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="brvm-safety", description="Calcule le Safety Score des actions BRVM."
    ).parse_args(argv)

    client: MongoClient = MongoClient(MONGO_URI)
    db = client[MONGO_DB]
    names = {d["ticker"]: d.get("nom", "") for d in db["instruments"].find({}, {"_id": 0})}

    seance = derniere_seance(db)
    scored = noter_et_stocker(db, seance)
    client.close()

    print(f"Safety Score calculé pour {len(scored)} titres, séance du {seance:%d/%m/%Y}.\n")
    print("Top 10 — les plus sûrs :")
    for ticker, row in scored.head(10).iterrows():
        print(f"  {row['safety_score']:5.1f}/100  {ticker:6s} {names.get(ticker, '')[:34]}")
    print("\nFlop 5 — les plus risqués :")
    for ticker, row in scored.tail(5).iterrows():
        print(f"  {row['safety_score']:5.1f}/100  {ticker:6s} {names.get(ticker, '')[:34]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
