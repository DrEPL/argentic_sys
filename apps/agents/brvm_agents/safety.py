"""Safety Score BRVM, agent Risk Manager (CDC §2.2.3).

Note sur 100 par titre coté (100 = plus sûr), sur un an glissant (252 séances de marché), depuis
``ohlcv_daily`` et ``indices_daily``. Six métriques pondérées :

- volatilité, ratio de Sharpe, VaR, max drawdown et bêta : rang du titre parmi les titres cotés ;
- liquidité : composite sur une échelle fixe (valeur échangée, fréquence de cotation, écart entre le
  plus haut et le plus bas). La rotation du flottant est rangée à côté, sans compter dans la note.

Une métrique absente n'est pas comptée : les poids des autres sont recalculés et la fiabilité du
score baisse. Sous ``SEUIL_LECTURE``, le score est marqué « lecture incomplète ». Un titre suspendu
n'est pas noté. Le sentiment (5 % au CDC) attend d'avoir prouvé son utilité (CDC §2.2.4).

La note des comptes (``comptes.py``) est calculée et rangée en même temps, à part du score.

Usage : ``python -m brvm_agents.safety [--tout]``
"""

from __future__ import annotations

import argparse
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd
from brvm_scraper.horodatage import ecrire
from brvm_scraper.statuts import titres_cotes
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database

from . import comptes, fiabilite
from .config import MONGO_DB, MONGO_URI, RISK_FREE_ANNUAL, TRADING_DAYS
from .indicateurs import haut_bas_fiable

INDICE_BETA, INDICE_REPLI = "BRVM30", "BRVMC"  # le BRVM-30 ne commence qu'en 2023
COUVERTURE_INDICE = 0.9  # part de la fenêtre que le BRVM-30 doit couvrir
WINDOW = TRADING_DAYS  # fenêtre glissante 1 an
MIN_OBS = 60  # rendements nécessaires pour une mesure de risque
SEUIL_LECTURE = 45  # fiabilité sous laquelle le score est une « lecture incomplète »

# Pondérations CDC §2.2.3, hors sentiment.
WEIGHTS = {
    "volatilite": 20,
    "sharpe": 20,
    "var95": 15,
    "max_drawdown": 15,
    "liquidite": 15,
    "beta": 10,
}
# True = plus grand est plus sûr ; False = plus petit est plus sûr. La liquidité est déjà sur 100.
HIGHER_IS_SAFER = {
    "volatilite": False,
    "sharpe": True,
    "var95": False,
    "max_drawdown": False,
    "beta": False,
}

# Liquidité composite : poids, puis bornes des échelles.
POIDS_LIQUIDITE = {"valeur_echangee": 50, "frequence_cotation": 30, "ecart_haut_bas": 20}
VALEUR_MIN, VALEUR_MAX = 10_000, 50_000_000  # FCFA par séance : 0 et 100 points
ECART_MAX = 0.075  # 0 point : la limite de variation d'une séance à la BRVM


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


def mesurer_risque(close: pd.Series, marche: pd.Series) -> dict[str, float]:
    """Volatilité, Sharpe, VaR, max drawdown et bêta. NaN pour une mesure impossible."""
    mesures = dict.fromkeys(HIGHER_IS_SAFER, float("nan"))
    ret = _log_returns(close)
    if len(ret) >= MIN_OBS:
        vol = float(ret.std() * np.sqrt(TRADING_DAYS))
        prices = close.tail(WINDOW)
        mesures["volatilite"] = vol
        if vol > 0:
            mesures["sharpe"] = float((ret.mean() * TRADING_DAYS - RISK_FREE_ANNUAL) / vol)
        mesures["var95"] = float(-np.percentile(ret, 5))
        mesures["max_drawdown"] = float(-(prices / prices.cummax() - 1).min())
    # Cours pris aux mêmes dates : après une absence, titre et indice couvrent la même période.
    pair = pd.concat([close, marche], axis=1, join="inner").apply(_log_returns)
    if len(pair) >= MIN_OBS and pair.iloc[:, 1].var() > 0:
        mesures["beta"] = float(pair.cov().iloc[0, 1] / pair.iloc[:, 1].var())
    return mesures


def mesurer_liquidite(
    barres: pd.DataFrame, seances: pd.DatetimeIndex, flottant: float | None = None
) -> dict[str, float]:
    """Liquidité sur 100, ses trois composantes et la rotation du flottant.

    Parameters
    ----------
    barres : DataFrame
        Barres du titre indexées par date : high, low, close, volume, ``haut_bas_fiable``.
    seances : DatetimeIndex
        Séances de marché de la fenêtre, depuis l'introduction du titre. Une séance sans barre
        compte comme une séance sans échange.
    flottant : float, optional
        Nombre de titres du flottant.
    """
    volume = barres["volume"].reindex(seances, fill_value=0)
    valeur = (barres["close"] * barres["volume"]).reindex(seances, fill_value=0).mean()
    # Sans échange, haut et bas sont égaux : l'écart serait nul pour un titre illiquide.
    observees = barres[haut_bas_fiable(barres) & (barres["volume"] > 0)]
    mesures = {
        "valeur_echangee": float(valeur),
        "frequence_cotation": float((volume > 0).mean()),
        "ecart_haut_bas": float(
            ((observees["high"] - observees["low"]) / observees["close"]).mean()
        ),
    }
    echelle = np.log(max(mesures["valeur_echangee"], VALEUR_MIN) / VALEUR_MIN)
    parts = pd.Series(
        {
            "valeur_echangee": echelle / np.log(VALEUR_MAX / VALEUR_MIN),
            "frequence_cotation": mesures["frequence_cotation"],
            "ecart_haut_bas": 1 - mesures["ecart_haut_bas"] / ECART_MAX,
        }
    ).clip(0, 1)
    poids = pd.Series(POIDS_LIQUIDITE).where(parts.notna())
    mesures["liquidite"] = float(100 * (parts * poids).sum() / poids.sum())
    mesures["rotation_flottant"] = (
        float(volume.mean() * TRADING_DAYS / flottant) if flottant else float("nan")
    )
    return mesures


def _indice_beta(db: Database, fenetre: pd.DatetimeIndex) -> tuple[str, pd.Series]:
    """Indice du bêta et ses niveaux : le BRVM-30 ou, s'il couvre trop peu, le Composite.

    Le même indice sert à tous les titres d'une séance, sinon leurs bêtas ne se comparent pas.
    """
    niveaux = pd.Series(dtype=float)
    for code in (INDICE_BETA, INDICE_REPLI):
        filtre = {"ticker": code, "date": {"$gte": fenetre[0], "$lte": fenetre[-1]}}
        points = {p["date"]: p["close"] for p in db["indices_daily"].find(filtre)}
        niveaux = pd.Series(points, dtype=float).reindex(fenetre).dropna()
        if len(niveaux) >= COUVERTURE_INDICE * len(fenetre):
            return code, niveaux
    return INDICE_REPLI, niveaux


def compute_metrics(db: Database, seance: datetime) -> pd.DataFrame:
    """Métriques brutes des titres cotés à ``seance``, sur la fenêtre glissante (252 séances).

    Les titres suspendus ou radiés sont exclus. Un titre coté mais pas échangé ce jour-là reste
    noté : son cours ancien compte dans la fiabilité.
    """
    calendrier = fiabilite.calendrier_marche(db, seance)
    if calendrier.empty:
        raise RuntimeError("Aucune séance de marché : lancer le backfill des cours et des indices.")
    fenetre = calendrier[-WINDOW - 1 :]  # 252 rendements demandent 253 cours
    indice, marche = _indice_beta(db, fenetre)
    flottants = {
        d["ticker"]: d["nombre_actions"] * d["flottant_pct"] / 100
        for d in db["instruments"].find()
        if d.get("nombre_actions") and d.get("flottant_pct")
    }
    rows: list[dict[str, Any]] = []
    for ticker in sorted(titres_cotes(db, seance)):
        filtre = {"ticker": ticker, "date": {"$gte": fenetre[0], "$lte": seance}}
        docs = list(db["ohlcv_daily"].find(filtre).sort("date", ASCENDING))
        if not docs:
            continue
        barres = pd.DataFrame(docs).set_index("date")
        premiere = db["ohlcv_daily"].find_one({"ticker": ticker}, sort=[("date", ASCENDING)])
        introduction = premiere["date"] if premiere else barres.index[0]
        seances = fenetre[-WINDOW:]
        rows.append(
            {
                "ticker": ticker,
                **mesurer_risque(barres["close"], marche),
                **mesurer_liquidite(
                    barres, seances[seances >= introduction], flottants.get(ticker)
                ),
                "indice_beta": indice,
            }
        )
    if not rows:
        raise RuntimeError("Aucun titre coté n'a de cours pour un Safety Score.")
    return pd.DataFrame(rows).set_index("ticker")


def safety_scores(metrics: pd.DataFrame, qualite: pd.Series) -> pd.DataFrame:
    """Convertit les métriques en sous-scores 0-100, puis en Safety Score.

    ``qualite`` : score de fiabilité des données par titre (``data_quality``). La fiabilité du score
    en est la part qui correspond aux poids disponibles.
    """
    scored = metrics.copy()
    total = pd.Series(0.0, index=metrics.index)
    poids = pd.Series(0.0, index=metrics.index)
    for metric, weight in WEIGHTS.items():
        if metric in HIGHER_IS_SAFER:
            percentile = metrics[metric].rank(pct=True)
            sub = 100 * (percentile if HIGHER_IS_SAFER[metric] else 1 - percentile)
        else:
            sub = metrics[metric]
        scored[f"sub_{metric}"] = sub
        total += sub.fillna(0) * weight
        poids += sub.notna() * weight
    scored["safety_score"] = (total / poids).round(1)
    couverture = poids / sum(WEIGHTS.values())
    scored["fiabilite"] = (qualite.reindex(metrics.index) * couverture).round(1)
    # Une fiabilité inconnue ne permet pas non plus de conclure.
    scored["lecture_incomplete"] = ~(scored["fiabilite"] >= SEUIL_LECTURE)
    return scored.sort_values(["lecture_incomplete", "safety_score"], ascending=[True, False])


def _valeur(val: Any) -> Any:
    """Valeur à ranger dans MongoDB.

    Les nombres sont arrondis : d'une machine à l'autre, les dernières décimales diffèrent.
    """
    if isinstance(val, dict):
        return {cle: _valeur(v) for cle, v in val.items()}
    if pd.isna(val):
        return None
    if isinstance(val, np.bool_):
        return bool(val)
    return val if isinstance(val, (str, int)) else round(float(val), 6)


def store_scores(db: Database, scored: pd.DataFrame, as_of: datetime) -> int:
    """Range les scores d'une séance dans ``risk_scores`` (clé ticker+date).

    Les titres notés auparavant pour cette séance et qui n'ont plus à l'être sont retirés.
    """
    collection = db["risk_scores"]
    collection.create_index([("ticker", ASCENDING), ("date", ASCENDING)], unique=True)
    ops = []
    for ticker, row in scored.iterrows():
        doc: dict[str, Any] = {str(key): _valeur(val) for key, val in row.items()}
        cle = {"ticker": ticker, "date": as_of}
        ops.append(ecrire(cle, doc | cle, remplacer=True))
    if ops:
        collection.bulk_write(ops)
        collection.delete_many({"date": as_of, "ticker": {"$nin": list(scored.index)}})
    return len(ops)


def noter_et_stocker(db: Database, seance: datetime) -> pd.DataFrame:
    """Calcule et range le Safety Score et la note des comptes d'une séance (clé titre + date).

    La fiabilité des données de la séance doit déjà être rangée dans ``data_quality``.
    """
    notes = db["data_quality"].find({"date": seance, "score": {"$exists": True}})
    qualite = pd.Series({d["ticker"]: d["score"] for d in notes}, dtype=float)
    scored = safety_scores(compute_metrics(db, seance), qualite)
    scored = scored.join(comptes.noter_comptes(db, seance, scored.index))
    store_scores(db, scored, seance)
    return scored


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="brvm-safety",
        description="Calcule la fiabilité, le Safety Score et la note des comptes des actions, "
        "à la dernière séance.",
    )
    parser.add_argument(
        "--tout",
        action="store_true",
        help="Refaire toutes les séances déjà notées (historique corrigé ou méthode modifiée)",
    )
    args = parser.parse_args(argv)

    client: MongoClient = MongoClient(MONGO_URI)
    db = client[MONGO_DB]
    names = {d["ticker"]: d.get("nom", "") for d in db["instruments"].find({}, {"_id": 0})}
    seances = sorted(db["risk_scores"].distinct("date")) if args.tout else [derniere_seance(db)]
    scored = pd.DataFrame()
    for seance in seances:
        fiabilite.evaluer_et_stocker(db, seance)
        scored = noter_et_stocker(db, seance)
        print(f"Séance du {seance:%d/%m/%Y} : {len(scored)} titres notés.")
    client.close()
    if scored.empty:
        print("Aucune séance déjà notée.")
        return 0

    print("\nDu plus sûr au plus risqué, avec la note des comptes :")
    for ticker, row in scored.iterrows():
        mention = "  lecture incomplète" if row["lecture_incomplete"] else ""
        nom = names.get(ticker, "")[:34]
        note = "    -" if pd.isna(row["note_comptes"]) else f"{row['note_comptes']:5.1f}"
        print(f"  {row['safety_score']:5.1f}/100  {note}  {ticker:6s} {nom:34s}{mention}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
