"""Prévision de volatilité, agent Prédicteur (CDC §2.2.2).

Pour chaque titre coté, volatilité attendue sur les 5, 20 et 60 prochaines séances de marché. C'est
la moyenne de deux estimations :

- la volatilité historique, sur un an ;
- un modèle GARCH(1,1) propre au titre, estimé sur quatre ans : une période agitée se prolonge
  quelques séances, puis la volatilité revient vers sa moyenne.

Un titre trop peu coté pour le GARCH garde sa seule volatilité historique. Les prévisions sont
rangées dans ``predictions``, une ligne par titre, séance et horizon.

Usage : ``python -m brvm_agents.volatilite [--tout | --evaluer]``
"""

from __future__ import annotations

import argparse
from datetime import datetime

import numpy as np
import pandas as pd
from brvm_scraper.horodatage import ecrire
from brvm_scraper.statuts import titres_cotes
from pymongo import ASCENDING, MongoClient
from pymongo.database import Database

from . import fiabilite
from .config import MONGO_DB, MONGO_URI, TRADING_DAYS
from .safety import MIN_OBS, derniere_seance

COLLECTION = "predictions"
HORIZONS = (5, 20, 60)  # séances de marché
FENETRE = 1000  # séances utilisées par le GARCH, environ quatre ans
COTATIONS_MIN = 250  # séances cotées dans la fenêtre, sans quoi pas de GARCH
# Couples (alpha, persistance) essayés : poids du dernier rendement, et part de l'écart à la
# moyenne qui reste d'une séance à la suivante.
_ALPHAS = (0.02, 0.04, 0.06, 0.08, 0.1, 0.13, 0.16, 0.2, 0.25, 0.3, 0.4)
_PERSISTANCES = (0.5, 0.7, 0.8, 0.85, 0.9, 0.93, 0.95, 0.97, 0.98, 0.99, 0.995)
GRILLE = np.array([(a, p) for p in _PERSISTANCES for a in _ALPHAS])


def ajuster_garch(carres: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """GARCH(1,1) de chaque titre : variance moyenne, variance de la prochaine séance, persistance.

    La variance moyenne est celle de la fenêtre. Alpha et la persistance sont le couple de
    ``GRILLE`` le plus vraisemblable, ce qui évite les échecs d'un optimiseur sur 48 titres.

    Parameters
    ----------
    carres : ndarray
        Rendements au carré, séances en lignes et titres en colonnes, NaN avant l'introduction.
    """
    moyenne = np.nanmean(carres, axis=0)
    connus = ~np.isnan(carres)
    alpha, persistance = GRILLE[:, :1], GRILLE[:, 1:]
    variance = np.tile(moyenne, (len(GRILLE), 1))
    perte = np.zeros_like(variance)
    for carre, connu in zip(np.where(connus, carres, moyenne), connus, strict=True):
        perte += connu * (np.log(variance) + carre / variance)
        variance = (1 - persistance) * moyenne + alpha * carre + (persistance - alpha) * variance
    choix = perte.argmin(axis=0)
    return moyenne, variance[choix, np.arange(len(choix))], GRILLE[choix, 1]


def prevoir(cours: pd.DataFrame) -> pd.DataFrame:
    """Volatilité annualisée attendue de chaque titre, par horizon.

    Parameters
    ----------
    cours : DataFrame
        Clôtures, séances de marché en lignes et titres en colonnes, NaN sans cotation.

    Returns
    -------
    DataFrame
        ``ticker``, ``horizon``, ``volatilite``, ``volatilite_historique`` et ``methode``
        (« garch » ou « historique »). Un titre de moins de ``MIN_OBS`` rendements n'y est pas.
    """
    cours = cours.tail(FENETRE + 1)
    # Une séance sans cotation ne change pas le cours : rendement nul, rattrapé à la suivante.
    carres = pd.DataFrame(np.log(cours.ffill())).diff() ** 2
    carres = carres.loc[:, carres.notna().sum() >= MIN_OBS]
    historique = carres.tail(TRADING_DAYS).mean()
    modelises = historique.index[
        (cours.notna().sum()[historique.index] >= COTATIONS_MIN) & (historique > 0)
    ]
    moyenne, prochaine, persistance = ajuster_garch(carres[modelises].to_numpy())
    lignes = []
    for horizon in HORIZONS:
        # Variance moyenne des séances 1 à horizon : l'écart à la moyenne fond d'un facteur
        # ``persistance`` à chaque séance.
        reste = (1 - persistance**horizon) / (horizon * (1 - persistance))
        garch = pd.Series(moyenne + (prochaine - moyenne) * reste, index=modelises)
        variance = historique.copy()
        variance[modelises] = (historique[modelises] + garch) / 2
        lignes.append(
            pd.DataFrame(
                {
                    "ticker": historique.index,
                    "horizon": horizon,
                    "volatilite": np.sqrt(TRADING_DAYS * variance).to_numpy(),
                    "volatilite_historique": np.sqrt(TRADING_DAYS * historique).to_numpy(),
                    "methode": np.where(historique.index.isin(modelises), "garch", "historique"),
                }
            )
        )
    return pd.concat(lignes, ignore_index=True)


def _cours(db: Database, tickers: set[str], seances: pd.DatetimeIndex) -> pd.DataFrame:
    """Clôtures des titres à ces séances, une colonne par titre."""
    filtre = {
        "ticker": {"$in": sorted(tickers)},
        "date": {"$gte": seances[0], "$lte": seances[-1]},
    }
    barres = db["ohlcv_daily"].find(filtre, {"_id": 0, "ticker": 1, "date": 1, "close": 1})
    tableau = pd.DataFrame(list(barres), columns=["ticker", "date", "close"])
    return tableau.pivot(index="date", columns="ticker", values="close").reindex(seances)


def prevoir_et_stocker(db: Database, seance: datetime) -> pd.DataFrame:
    """Calcule et range les prévisions des titres cotés à ``seance`` (clé titre, date, horizon)."""
    calendrier = fiabilite.calendrier_marche(db, seance)
    if calendrier.empty:
        raise RuntimeError("Aucune séance de marché : lancer le backfill des cours et des indices.")
    previsions = prevoir(_cours(db, titres_cotes(db, seance), calendrier[-FENETRE - 1 :]))
    collection = db[COLLECTION]
    cle = [("ticker", ASCENDING), ("date", ASCENDING), ("horizon", ASCENDING)]
    collection.create_index(cle, unique=True)
    # Arrondi : d'une machine à l'autre, les dernières décimales diffèrent.
    lignes = [ligne | {"date": seance} for ligne in previsions.round(6).to_dict("records")]
    if lignes:
        collection.bulk_write(
            [ecrire({c: ligne[c] for c, _ in cle}, ligne, remplacer=True) for ligne in lignes]
        )
    titres = sorted({ligne["ticker"] for ligne in lignes})
    collection.delete_many({"date": seance, "ticker": {"$nin": titres}})
    return previsions


def evaluer(cours: pd.DataFrame, debut: datetime, pas: int = 20) -> pd.DataFrame:
    """Rejoue les prévisions sur le passé, toutes les ``pas`` séances depuis ``debut``.

    Chaque prévision n'utilise que les cours connus à sa date. Elle est comparée à la volatilité
    constatée ensuite, et à la volatilité historique simple (critère de succès du CDC §2.2.2).

    Returns
    -------
    DataFrame
        Par horizon : nombre de prévisions, erreur absolue moyenne de la prévision et de la
        volatilité historique, en points de volatilité, et nombre de titres mieux prévus.
    """
    # Après la dernière cotation d'un titre radié ou suspendu, il n'y a plus rien à constater.
    constates = pd.DataFrame(np.log(cours.ffill(limit_area="inside"))).diff() ** 2
    premiere = len(cours[cours.index < pd.Timestamp(debut)])
    lignes = []
    for i in range(premiere, len(cours) - min(HORIZONS), pas):
        prevues = prevoir(cours.iloc[: i + 1])
        for horizon in HORIZONS:
            suite = constates.iloc[i + 1 : i + 1 + horizon]
            if len(suite) == horizon:
                variance = suite.mean().where(suite.notna().all())
                constatee = prevues["ticker"].map(np.sqrt(TRADING_DAYS * variance))
                lot = prevues[prevues["horizon"] == horizon].assign(constatee=constatee)
                lignes.append(lot.dropna())
    tout = pd.concat(lignes)
    for colonne in ("volatilite", "volatilite_historique"):
        tout[f"erreur_{colonne}"] = 100 * (tout[colonne] - tout["constatee"]).abs()
    erreurs = ["erreur_volatilite", "erreur_volatilite_historique"]
    par_titre = tout.groupby(["horizon", "ticker"])[erreurs].mean()
    mieux = par_titre[erreurs[0]] < par_titre[erreurs[1]]
    bilan = tout.groupby("horizon")[erreurs].mean()
    bilan.insert(0, "previsions", tout.groupby("horizon").size())
    bilan["titres_mieux_prevus"] = mieux.groupby("horizon").sum()
    bilan["titres"] = mieux.groupby("horizon").size()
    return bilan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="brvm-volatilite",
        description="Prévoit la volatilité des actions à 5, 20 et 60 séances.",
    )
    choix = parser.add_mutually_exclusive_group()
    choix.add_argument("--tout", action="store_true", help="Refaire toutes les séances déjà notées")
    choix.add_argument(
        "--evaluer",
        action="store_true",
        help="Mesurer l'erreur des prévisions sur les cours depuis 2012, sans rien ranger",
    )
    args = parser.parse_args(argv)

    client: MongoClient = MongoClient(MONGO_URI)
    db = client[MONGO_DB]
    if args.evaluer:
        calendrier = fiabilite.calendrier_marche(db, derniere_seance(db))
        cours = _cours(db, set(db["ohlcv_daily"].distinct("ticker")), calendrier)
        print(evaluer(cours, datetime(2012, 1, 1)).round(2).to_string())
        client.close()
        return 0

    seances = sorted(db["risk_scores"].distinct("date")) if args.tout else [derniere_seance(db)]
    previsions = pd.DataFrame()
    for seance in seances:
        previsions = prevoir_et_stocker(db, seance)
        print(f"Séance du {seance:%d/%m/%Y} : {previsions['ticker'].nunique()} titres prévus.")
    client.close()
    if previsions.empty:
        print("Aucune prévision.")
        return 0
    tableau = previsions.pivot(index="ticker", columns="horizon", values="volatilite")
    tableau.insert(0, "un an", previsions.groupby("ticker")["volatilite_historique"].first())
    print("\nVolatilité annualisée, en % : sur l'année passée, puis prévue à 5, 20 et 60 séances")
    print((100 * tableau.sort_values(5)).round(1).to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
