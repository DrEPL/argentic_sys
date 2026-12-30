"""Fourchettes de prix, agent Prédicteur (CDC §2.2.2).

Trois scénarios par titre et par horizon, tirés de la volatilité prévue :

- ``prix_5``, scénario bas : le cours finit plus bas 5 fois sur 100 ;
- ``prix_50``, scénario médian : le cours du jour, car le sens du cours ne se prévoit pas ;
- ``prix_95``, scénario haut : le cours finit plus haut 5 fois sur 100.

Les deux bornes sont réglées chaque semaine sur les prévisions rejouées des cinq dernières années,
tous titres confondus. Le module ne lit pas la base : ``volatilite.py`` lui donne ces prévisions et
range les résultats.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .config import TRADING_DAYS

NIVEAUX = [0.05, 0.95]
MEMOIRE = 5 * 250  # séances sur lesquelles les bornes sont réglées
SUIVI = 250  # séances sur lesquelles leur justesse est contrôlée chaque semaine


def mouvement(previsions: pd.DataFrame) -> pd.Series:
    """Mouvement attendu d'ici l'horizon : la volatilité prévue, ramenée à cette durée."""
    return previsions["volatilite"] * np.sqrt(previsions["horizon"] / TRADING_DAYS)


def bornes(rejeu: pd.DataFrame, position: int) -> pd.DataFrame:
    """Bornes de chaque horizon, avec les seuls cours connus à la séance ``position``.

    Une borne est un rendement divisé par le mouvement attendu : -1,3 veut dire « 1,3 fois le
    mouvement attendu, vers le bas ».

    Parameters
    ----------
    rejeu : DataFrame
        Prévisions passées et leur issue, voir ``volatilite.rejouer``.
    position : int
        Rang de la séance dans le calendrier.

    Returns
    -------
    DataFrame
        ``bas`` et ``haut`` par horizon.
    """
    echeance = rejeu["position"] + rejeu["horizon"]
    connus = rejeu[(echeance <= position) & (echeance > position - MEMOIRE)]
    return (
        connus.groupby("horizon")["ecart"]
        .quantile(NIVEAUX)
        .unstack()
        .set_axis(["bas", "haut"], axis=1)
    )


def couverture(rejeu: pd.DataFrame, debut: int) -> pd.DataFrame:
    """Part des cours qui ont fini dans leur fourchette, pour les prévisions depuis ``debut``.

    Chaque fourchette utilise les bornes connues à sa date. Une fourchette juste contient le cours
    90 fois sur 100.

    Returns
    -------
    DataFrame
        Par horizon : nombre de ``previsions``, et part des cours finis ``dedans``, ``sous`` la
        borne basse et ``sur`` la borne haute.
    """
    lot = rejeu[rejeu["position"] >= debut].dropna(subset=["ecart"])
    connues = {p: bornes(rejeu, p) for p in lot["position"].unique()}
    lot = lot.join(pd.concat(connues, names=["position"]), on=["position", "horizon"])
    lot = lot.dropna(subset=["bas"])
    lot["sous"] = lot["ecart"] < lot["bas"]
    lot["sur"] = lot["ecart"] > lot["haut"]
    lot["dedans"] = ~(lot["sous"] | lot["sur"])
    par_horizon = lot.groupby("horizon")
    bilan = par_horizon[["dedans", "sous", "sur"]].mean()
    bilan.insert(0, "previsions", par_horizon.size())
    return bilan


def appliquer(
    previsions: pd.DataFrame, cours: pd.Series, calibration: pd.DataFrame
) -> pd.DataFrame:
    """Ajoute à chaque prévision les trois scénarios de prix, en FCFA entiers.

    Parameters
    ----------
    previsions : DataFrame
        Résultat de ``volatilite.prevoir``.
    cours : Series
        Dernier cours connu de chaque titre.
    calibration : DataFrame
        Résultat de ``bornes``.
    """
    dernier = previsions["ticker"].map(cours)
    attendu = mouvement(previsions)
    bas, haut = (previsions["horizon"].map(calibration[cote]) for cote in ("bas", "haut"))
    return previsions.assign(
        prix_5=(dernier * np.exp(bas * attendu)).round(),
        prix_50=dernier,
        prix_95=(dernier * np.exp(haut * attendu)).round(),
    )
