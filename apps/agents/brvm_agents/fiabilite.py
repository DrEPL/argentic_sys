"""Score de fiabilité des données par titre, de 0 à 100 (CDC F01-09).

Part de 100 et retire des points, sur les 252 dernières séances de marché (calendrier du BRVM
Composite). « Fragile » sous 60.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd
from brvm_scraper.horodatage import ecrire
from pymongo import ASCENDING, DESCENDING
from pymongo.database import Database

from .config import TRADING_DAYS

SEUIL_FRAGILE = 60
# Pénalités maximales en points (barème proposé, voir DECISIONS.md).
PENALITES = {
    "cours_absents": 40,
    "dernier_cours_ancien": 30,
    "historique_court": 20,
    "seances_sans_volume": 25,
    "cours_figes": 15,
    "dividende_non_confirme": 10,
}
RETARD_MAX = 10  # séances de retard au-delà desquelles la pénalité est entière


def evaluer(
    df: pd.DataFrame, calendrier: pd.DatetimeIndex, dividende_confirme: bool = True
) -> dict[str, Any]:
    """Note un titre à partir de ses barres (close, volume) et du calendrier de marché."""
    fenetre = calendrier[-TRADING_DAYS:]
    cotees = fenetre[fenetre >= df.index[0]]  # une introduction récente n'est pas une absence
    recentes = df[df.index.isin(cotees)]
    retard = len(calendrier[calendrier > df.index[-1]])
    parts = {
        "cours_absents": 1 - len(recentes) / len(cotees) if len(cotees) else 1.0,
        "dernier_cours_ancien": min(retard / RETARD_MAX, 1.0),
        "historique_court": 1 - min(len(df) / TRADING_DAYS, 1.0),
        "seances_sans_volume": float((recentes["volume"] == 0).mean()) if len(recentes) else 1.0,
        "cours_figes": float((recentes["close"].diff() == 0).mean()) if len(recentes) else 1.0,
        "dividende_non_confirme": 0.0 if dividende_confirme else 1.0,
    }
    penalites = {nom: round(PENALITES[nom] * part, 1) for nom, part in parts.items()}
    score = round(max(0.0, 100 - sum(penalites.values())), 1)
    return {"score": score, "fragile": score < SEUIL_FRAGILE, "penalites": penalites}


def calendrier_marche(db: Database, seance: datetime) -> pd.DatetimeIndex:
    """Séances de marché jusqu'à ``seance``, d'après le BRVM Composite.

    Un point d'indice sans aucun cours d'action n'est pas une séance (jour férié dans la source).
    """
    points = db["indices_daily"].find({"ticker": "BRVMC", "date": {"$lte": seance}}, {"date": 1})
    cotees = set(db["ohlcv_daily"].distinct("date"))
    return pd.DatetimeIndex(sorted({p["date"] for p in points} & cotees))


def dividendes_non_confirmes(db: Database, seance: datetime) -> set[str]:
    """Titres dont le montant du dernier dividende payé n'a que le calendrier pour source.

    Un montant est confirmé s'il vient d'un avis ou d'une annonce du BOC, ou si la colonne
    « Dernier dividende payé » du BOC donne le même.
    """
    fiches = db["dividends"].find({"date_paiement": {"$lte": seance}})
    dernieres = {f["ticker"]: f for f in fiches.sort("date_paiement", ASCENDING)}
    return {
        ticker
        for ticker, fiche in dernieres.items()
        if fiche["origine_montant"] == "calendrier" and not fiche["confirme"]
    }


def evaluer_et_stocker(db: Database, seance: datetime) -> dict[str, Any]:
    """Note tous les titres à la date ``seance`` et range le résultat dans ``data_quality``.

    ``devenus_fragiles`` : titres fragiles qui ne l'étaient pas à leur note précédente (F04-07).
    """
    calendrier = calendrier_marche(db, seance)
    qualite = db["data_quality"]
    non_confirmes = dividendes_non_confirmes(db, seance)
    ops, fragiles, devenus = [], [], []
    for ticker in db["ohlcv_daily"].distinct("ticker"):
        barres = pd.DataFrame(
            list(
                db["ohlcv_daily"]
                .find(
                    {"ticker": ticker, "date": {"$lte": seance}},
                    {"_id": 0, "date": 1, "close": 1, "volume": 1},
                )
                .sort("date", ASCENDING)
            )
        )
        if barres.empty:
            continue
        note = evaluer(barres.set_index("date"), calendrier, ticker not in non_confirmes)
        if note["fragile"]:
            fragiles.append(ticker)
            precedente = qualite.find_one(
                {"ticker": ticker, "date": {"$lt": seance}, "score": {"$exists": True}},
                sort=[("date", DESCENDING)],
            )
            if precedente and not precedente["fragile"]:
                devenus.append(ticker)
        ops.append(ecrire({"ticker": ticker, "date": seance}, note))
    if ops:
        qualite.create_index([("ticker", ASCENDING), ("date", ASCENDING)], unique=True)
        qualite.bulk_write(ops, ordered=False)
    return {"titres": len(ops), "fragiles": fragiles, "devenus_fragiles": devenus}
