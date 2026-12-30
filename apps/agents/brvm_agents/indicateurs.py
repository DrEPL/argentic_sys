"""Indicateurs techniques du Collecteur (CDC §2.2.1), rangés dans la collection ``indicators``.

Réglages publiés : RSI 14, MACD 12/26/9, Bollinger 20 ± 2 écarts-types, stochastique 14/3,
EMA 20/50/200, Z-score sur 252 séances, ADX 14, ATR 14, OBV. RSI, ADX et ATR utilisent le
lissage de Wilder. ATR, ADX et stochastique dépendent de la fourchette haut-bas : ils ne sont
calculés que sur les séances où elle est fiable, et restent vides pour les autres.

Usage : ``python -m brvm_agents.indicateurs`` recalcule tout l'historique (après un backfill).
"""

from __future__ import annotations

import argparse
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd
from pymongo import ASCENDING, MongoClient, UpdateOne
from pymongo.database import Database

from .config import MONGO_DB, MONGO_URI

COLLECTION = "indicators"
HAUT_BAS_DEPUIS = pd.Timestamp(2014, 1, 1)  # haut/bas synthétiques avant 2014 (DECISIONS.md)
SEANCES_RECENTES = 30  # réécrites chaque soir : leur haut/bas a pu être complété entre-temps
_LOT = 5000


def _wilder(serie: pd.Series, periode: int = 14) -> pd.Series:
    """Moyenne de Wilder, amorcée par la moyenne simple des ``periode`` premières valeurs."""
    valeurs = serie.dropna()
    if len(valeurs) < periode:
        return pd.Series(np.nan, index=serie.index)
    amorce = pd.Series([valeurs.iloc[:periode].mean()], index=[valeurs.index[periode - 1]])
    suite = pd.concat([amorce, valeurs.iloc[periode:]])
    return suite.ewm(alpha=1 / periode, adjust=False).mean().reindex(serie.index)


def _ema(serie: pd.Series, periode: int) -> pd.Series:
    return serie.ewm(span=periode, adjust=False, min_periods=periode).mean()


def _rsi(close: pd.Series) -> pd.Series:
    delta = close.diff()
    hausse, baisse = _wilder(delta.clip(lower=0)), _wilder(-delta.clip(upper=0))
    total = hausse + baisse
    # Cours figé : ni hausse ni baisse, RSI neutre plutôt qu'indéfini.
    return (100 * hausse / total.where(total > 0)).mask(total == 0, 50.0)


def haut_bas_fiable(df: pd.DataFrame) -> pd.Series:
    """Séances dont le plus haut et le plus bas sont réels."""
    fiable = pd.Series(df.index >= HAUT_BAS_DEPUIS, index=df.index)
    if "haut_bas_fiable" in df:
        fiable &= df["haut_bas_fiable"].ne(False)  # champ absent des anciennes barres : fiable
    return fiable


def _haut_bas(df: pd.DataFrame) -> pd.DataFrame:
    """ATR, ADX et stochastique, sur les seules séances à haut/bas fiable."""
    high, low, close = df["high"], df["low"], df["close"]
    veille = close.shift(1)
    vrai_ecart = pd.concat([high - low, (high - veille).abs(), (low - veille).abs()], axis=1)
    atr = _wilder(vrai_ecart.max(axis=1).where(veille.notna()))

    monte, baisse = high.diff(), -low.diff()
    dm_plus = monte.where((monte > baisse) & (monte > 0), 0.0).where(veille.notna())
    dm_moins = baisse.where((baisse > monte) & (baisse > 0), 0.0).where(veille.notna())
    di_plus = 100 * _wilder(dm_plus) / atr.where(atr > 0)
    di_moins = 100 * _wilder(dm_moins) / atr.where(atr > 0)
    somme = di_plus + di_moins
    dx = (100 * (di_plus - di_moins).abs() / somme.where(somme > 0)).mask(somme == 0, 0.0)

    plus_bas, plus_haut = low.rolling(14).min(), high.rolling(14).max()
    etendue = plus_haut - plus_bas
    stoch_k = 100 * (close - plus_bas) / etendue.where(etendue > 0)
    return pd.DataFrame(
        {
            "atr14": atr,
            "adx14": _wilder(dx),
            "stoch_k": stoch_k,
            "stoch_d": stoch_k.rolling(3).mean(),
        }
    )


def calculer(df: pd.DataFrame) -> pd.DataFrame:
    """Calcule tous les indicateurs d'un titre.

    Parameters
    ----------
    df : DataFrame
        Barres indexées par date croissante : open, high, low, close, volume et, si elle est
        connue, la colonne ``haut_bas_fiable``.

    Returns
    -------
    DataFrame
        Une ligne par séance ; NaN tant que l'historique est trop court.
    """
    close = df["close"]
    macd = _ema(close, 12) - _ema(close, 26)
    signal = macd.dropna().ewm(span=9, adjust=False, min_periods=9).mean().reindex(df.index)
    moyenne20, ecart20 = close.rolling(20).mean(), close.rolling(20).std(ddof=0)
    ecart252 = close.rolling(252).std()
    out = pd.DataFrame(
        {
            "rsi14": _rsi(close),
            "macd": macd,
            "macd_signal": signal,
            "macd_histogramme": macd - signal,
            "bollinger_moyenne": moyenne20,
            "bollinger_haut": moyenne20 + 2 * ecart20,
            "bollinger_bas": moyenne20 - 2 * ecart20,
            "ema20": _ema(close, 20),
            "ema50": _ema(close, 50),
            "ema200": _ema(close, 200),
            "zscore252": (close - close.rolling(252).mean()) / ecart252.where(ecart252 > 0),
            "obv": (np.sign(close.diff()).fillna(0) * df["volume"]).cumsum(),
        }
    )
    return out.join(_haut_bas(df[haut_bas_fiable(df)]))


def _barres(db: Database, ticker: str, seance: datetime | None) -> pd.DataFrame:
    filtre: dict[str, Any] = {"ticker": ticker}
    if seance is not None:
        filtre["date"] = {"$lte": seance}
    champs = {
        "_id": 0,
        "date": 1,
        "high": 1,
        "low": 1,
        "close": 1,
        "volume": 1,
        "haut_bas_fiable": 1,
    }
    curseur = db["ohlcv_daily"].find(filtre, champs).sort("date", ASCENDING)
    df = pd.DataFrame(list(curseur))
    return df if df.empty else df.set_index("date")


def calculer_et_stocker(db: Database, seance: datetime | None = None, tout: bool = False) -> int:
    """Calcule et range les indicateurs de tous les titres jusqu'à ``seance``.

    Seules les dernières séances sont réécrites, sauf pour un titre encore sans indicateurs
    ou si ``tout`` est vrai. Les lignes dont la barre n'existe plus sont supprimées. Retourne le
    nombre de lignes écrites.
    """
    collection = db[COLLECTION]
    collection.create_index([("ticker", ASCENDING), ("date", ASCENDING)], unique=True)
    connus = set(collection.distinct("ticker"))
    ecrites = 0
    for ticker in db["ohlcv_daily"].distinct("ticker"):
        df = _barres(db, ticker, seance)
        if df.empty:
            continue
        lignes = calculer(df)
        if not tout and ticker in connus:
            lignes = lignes.tail(SEANCES_RECENTES)
        ops = [
            UpdateOne(
                {"ticker": ticker, "date": date.to_pydatetime()},
                {"$set": {k: (None if pd.isna(v) else float(v)) for k, v in ligne.items()}},
                upsert=True,
            )
            for date, ligne in zip(lignes.index, lignes.to_dict("records"), strict=True)
        ]
        for debut in range(0, len(ops), _LOT):
            collection.bulk_write(ops[debut : debut + _LOT], ordered=False)
        dates: dict[str, Any] = {"$nin": [j.to_pydatetime() for j in df.index]}
        if seance is not None:
            dates["$lte"] = seance  # les séances suivantes n'ont pas été relues
        collection.delete_many({"ticker": ticker, "date": dates})
        ecrites += len(ops)
    return ecrites


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="brvm-indicateurs",
        description="Recalcule les indicateurs techniques sur tout l'historique.",
    ).parse_args(argv)
    client: MongoClient = MongoClient(MONGO_URI)
    ecrites = calculer_et_stocker(client[MONGO_DB], tout=True)
    client.close()
    print(f"{ecrites} lignes d'indicateurs écrites.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
