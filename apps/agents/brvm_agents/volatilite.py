"""Prévision de volatilité, agent Prédicteur (CDC §2.2.2).

Pour chaque titre coté, volatilité attendue sur les 5, 20 et 60 prochaines séances de marché. C'est
la moyenne de deux estimations :

- la volatilité historique, sur un an ;
- un modèle GARCH(1,1) propre au titre, estimé sur quatre ans : une période agitée se prolonge
  quelques séances, puis la volatilité revient vers sa moyenne.

Un titre trop peu coté pour le GARCH garde sa seule volatilité historique. Les prévisions sont
rangées dans ``predictions``, une ligne par titre, séance et horizon, avec les fourchettes de prix
qui en sont tirées (``fourchettes.py``). Les bornes de ces fourchettes sont réglées une fois par
semaine et gardées dans ``calibrations``, avec leur justesse constatée.

Usage : ``python -m brvm_agents.volatilite [--tout | --evaluer]``
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
from brvm_scraper.horodatage import ecrire
from brvm_scraper.statuts import titres_cotes
from pymongo import ASCENDING, MongoClient
from pymongo.database import Database

from . import fiabilite, fourchettes
from .config import MONGO_DB, MONGO_URI, TRADING_DAYS
from .safety import MIN_OBS, derniere_seance

COLLECTION = "predictions"
CALIBRATIONS = "calibrations"
HORIZONS = (5, 20, 60)  # séances de marché
FENETRE = 1000  # séances utilisées par le GARCH, environ quatre ans
COTATIONS_MIN = 250  # séances cotées dans la fenêtre, sans quoi pas de GARCH
PAS = 5  # une prévision rejouée par semaine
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


def _calendrier(db: Database, seance: datetime) -> pd.DatetimeIndex:
    """Séances de marché jusqu'à ``seance``."""
    calendrier = fiabilite.calendrier_marche(db, seance)
    if calendrier.empty:
        raise RuntimeError("Aucune séance de marché : lancer le backfill des cours et des indices.")
    return calendrier


def _seance_de_reglage(calendrier: pd.DatetimeIndex, seance: datetime) -> datetime:
    """Dernière séance de la semaine d'avant : ses bornes servent toute la semaine."""
    lundi = seance - timedelta(days=seance.weekday())
    return calendrier[calendrier < lundi][-1].to_pydatetime()


def _ranger(
    db: Database, nom: str, cle: list[str], seance: datetime, tableau: pd.DataFrame
) -> None:
    """Écrit les lignes de ``tableau``, datées de ``seance``, sous une clé unique."""
    db[nom].create_index([(champ, ASCENDING) for champ in cle], unique=True)
    # Arrondi : d'une machine à l'autre, les dernières décimales diffèrent.
    lignes = [ligne | {"date": seance} for ligne in tableau.round(6).to_dict("records")]
    if lignes:
        db[nom].bulk_write(
            [
                ecrire({champ: ligne[champ] for champ in cle}, ligne, remplacer=True)
                for ligne in lignes
            ]
        )


def prevoir_et_stocker(db: Database, seance: datetime) -> pd.DataFrame:
    """Calcule et range les prévisions et les fourchettes des titres cotés à ``seance``."""
    calendrier = _calendrier(db, seance)
    reglage = _seance_de_reglage(calendrier, seance)
    calibration = pd.DataFrame(list(db[CALIBRATIONS].find({"date": reglage})))
    if calibration.empty:
        calibration = calibrer_et_stocker(db, reglage)
    cours = _cours(db, titres_cotes(db, seance), calendrier[-FENETRE - 1 :])
    previsions = fourchettes.appliquer(
        prevoir(cours), cours.ffill().iloc[-1], calibration.set_index("horizon")
    )
    _ranger(db, COLLECTION, ["ticker", "date", "horizon"], seance, previsions)
    titres = sorted(previsions["ticker"].unique())
    db[COLLECTION].delete_many({"date": seance, "ticker": {"$nin": titres}})
    return previsions


def calibrer_et_stocker(db: Database, seance: datetime) -> pd.DataFrame:
    """Règle les bornes des fourchettes à ``seance``, et range leur justesse sur la dernière année.

    Tous les titres comptent, même radiés ou suspendus depuis.
    """
    calendrier = _calendrier(db, seance)
    cours = _cours(db, set(db["ohlcv_daily"].distinct("ticker")), calendrier)
    fin = len(cours) - 1
    suivi = fin - fourchettes.SUIVI
    rejeu = rejouer(cours, suivi - fourchettes.MEMOIRE - max(HORIZONS))
    calibration = fourchettes.bornes(rejeu, fin).join(fourchettes.couverture(rejeu, suivi))
    calibration = calibration.reset_index()
    _ranger(db, CALIBRATIONS, ["date", "horizon"], seance, calibration)
    return calibration


def rejouer(cours: pd.DataFrame, debut: int = 0) -> pd.DataFrame:
    """Refait les prévisions passées, une par semaine, et relève ce qui s'est produit ensuite.

    Chaque prévision n'utilise que les cours connus à sa date.

    Parameters
    ----------
    cours : DataFrame
        Clôtures, comme pour ``prevoir``.
    debut : int
        Rang de la première séance à rejouer.

    Returns
    -------
    DataFrame
        Colonnes de ``prevoir``, plus ``position`` (rang de la séance), ``constatee`` (volatilité
        constatée) et ``ecart`` (rendement constaté, divisé par le mouvement attendu).
    """
    # Après la dernière cotation d'un titre radié ou suspendu, il n'y a plus rien à constater.
    journal = pd.DataFrame(np.log(cours.ffill(limit_area="inside")))
    carres = journal.diff() ** 2
    lignes = []
    for i in range(len(cours) - 1 - min(HORIZONS), max(debut, 0) - 1, -PAS):
        prevues = prevoir(cours.iloc[: i + 1])
        for horizon in HORIZONS:
            fin = i + horizon
            if fin < len(cours) and not prevues.empty:
                rendement = journal.iloc[fin] - journal.iloc[i]
                variance = carres.iloc[i + 1 : fin + 1].mean().where(rendement.notna())
                lot = prevues[prevues["horizon"] == horizon]
                attendu = fourchettes.mouvement(lot).where(lot["volatilite"] > 0)
                lignes.append(
                    lot.assign(
                        position=i,
                        constatee=lot["ticker"].map(np.sqrt(TRADING_DAYS * variance)),
                        ecart=lot["ticker"].map(rendement) / attendu,
                    )
                )
    return pd.concat(lignes, ignore_index=True).dropna(subset=["constatee"])


def evaluer(rejeu: pd.DataFrame) -> pd.DataFrame:
    """Erreur des prévisions face à la volatilité constatée ensuite.

    Elle est comparée à celle de la volatilité historique simple (critère de succès du CDC §2.2.2).

    Returns
    -------
    DataFrame
        Par horizon : nombre de prévisions, erreur absolue moyenne de la prévision et de la
        volatilité historique, en points de volatilité, et nombre de titres mieux prévus.
    """
    tout = rejeu.copy()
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
        description="Prévoit la volatilité des actions et leurs fourchettes de prix.",
    )
    choix = parser.add_mutually_exclusive_group()
    choix.add_argument("--tout", action="store_true", help="Refaire toutes les séances déjà notées")
    choix.add_argument(
        "--evaluer",
        action="store_true",
        help="Mesurer la justesse des prévisions sur les cours depuis 2012, sans rien ranger",
    )
    args = parser.parse_args(argv)

    client: MongoClient = MongoClient(MONGO_URI)
    db = client[MONGO_DB]
    calendrier = _calendrier(db, derniere_seance(db))
    if args.evaluer:
        cours = _cours(db, set(db["ohlcv_daily"].distinct("ticker")), calendrier)
        client.close()
        debut = len(calendrier[calendrier < datetime(2012, 1, 1)])
        rejeu = rejouer(cours, debut - fourchettes.MEMOIRE - max(HORIZONS))
        print("Volatilité : erreur moyenne en points, et nombre de titres mieux prévus")
        print(evaluer(rejeu[rejeu["position"] >= debut]).round(2).to_string())
        print("\nFourchettes : part des cours finis dedans (90 % attendus), sous et sur les bornes")
        print(fourchettes.couverture(rejeu, debut).round(3).to_string())
        return 0

    seances = [derniere_seance(db)]
    if args.tout:
        seances = sorted(db["risk_scores"].distinct("date"))
        for reglage in sorted({_seance_de_reglage(calendrier, seance) for seance in seances}):
            bilan = calibrer_et_stocker(db, reglage).round(3)
            print(f"Bornes réglées au {reglage:%d/%m/%Y} :\n{bilan.to_string(index=False)}")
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
    prix = previsions.pivot(index="ticker", columns="horizon", values=["prix_5", "prix_95"])
    prix = prix.swaplevel(axis=1).sort_index(axis=1)
    prix.insert(0, "cours", previsions.groupby("ticker")["prix_50"].first())
    print("\nFourchettes de prix en FCFA : scénarios bas et haut à 5, 20 et 60 séances")
    print(prix.to_string(float_format="%.0f"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
