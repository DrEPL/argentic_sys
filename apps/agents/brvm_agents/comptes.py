"""Note des comptes d'une société cotée, agent Risk Manager (CDC §2.2.3).

Le Safety Score regarde le cours, cette note regarde l'entreprise. Elle va de 0 à 100, avec cinq
critères à 20 % :

- rentabilité : résultat net rapporté aux capitaux propres ;
- croissance sur quatre ans : chiffre d'affaires (40 %) et bénéfice (60 %) ;
- solidité : capitaux propres rapportés au bilan, ou ratio de solvabilité pour une société
  financière ;
- prix payé : bénéfice par action rapporté au cours, l'inverse du PER ;
- dividende : dernier dividende net rapporté au cours.

Chaque mesure se compare à la médiane du secteur : 50 points à la médiane, 100 au double, 0 pour une
perte ou un dividende nul. Un critère absent n'est pas compté, et il n'y a pas de note sous
``COUVERTURE_MIN``. Le calcul est lancé avec le Safety Score (``safety.py``) et rangé avec lui.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

import pandas as pd
from brvm_scraper.boc import SECTEURS
from pymongo import ASCENDING, DESCENDING
from pymongo.database import Database

POIDS = {
    "rentabilite": 20,
    "croissance_ca": 8,
    "croissance_benefice": 12,
    "solidite": 20,
    "prix": 20,
    "dividende": 20,
}
COUVERTURE_MIN = 60  # poids des critères disponibles en dessous duquel il n'y a pas de note
SOCIETES_MIN = 5  # sociétés du secteur nécessaires pour une médiane
FINANCE, HORS_FINANCE = SECTEURS["FIN"], "HORS SERVICES FINANCIERS"
ANNEES_CROISSANCE = 4  # la source donne cinq exercices
AGE_COMPTES_MAX = 2  # en années : au-delà, les comptes ne disent plus rien de l'entreprise
MOIS_DIVIDENDE = 10  # 95 % des dividendes sont payés avant la fin de septembre
TITRE_RECENT = timedelta(days=365)

Fiche = dict[str, Any]
INCONNU = float("nan")


def _rapport(valeur: float | None, base: float | None) -> float:
    """``valeur / base``. Rien ne se mesure depuis une base négative, sauf une perte : 0."""
    if valeur is None or base is None:
        return INCONNU
    if base <= 0:
        return 0.0 if valeur <= 0 else INCONNU
    return valeur / base


def mesurer_comptes(fiche: Fiche, ancienne: Fiche, finance: bool) -> dict[str, float]:
    """Rentabilité, croissance et solidité, d'après un exercice et celui de quatre ans plus tôt."""
    fonds, bilan = fiche.get("capitaux_propres"), fiche.get("total_bilan")
    if finance:
        ratio = fiche.get("ratio_de_solvabilite")
        solidite = INCONNU if ratio is None else ratio
    else:
        solidite = 100 * _rapport(fonds, bilan)
        if solidite > 100:  # erreur d'unité dans la source
            solidite = INCONNU
    resultat = fiche.get("resultat_net")
    return {
        "rentabilite": 100 * _rapport(resultat, fonds),
        "croissance_ca": _rapport(fiche.get("ca"), ancienne.get("ca")),
        "croissance_benefice": _rapport(resultat, ancienne.get("resultat_net")),
        "solidite": solidite,
    }


def dernier_dividende(dividendes: Iterable[Fiche], seance: datetime) -> float | None:
    """Dernier dividende net annoncé, en FCFA par action d'aujourd'hui.

    À partir d'octobre, seul compte celui de l'exercice précédent, presque toujours payé à cette
    date. NaN si son montant net n'est pas connu, None si la société n'en verse pas.
    """
    exercice = seance.year - (1 if seance.month >= MOIS_DIVIDENDE else 2)
    connus = [
        d
        for d in dividendes
        if d["exercice"] >= exercice
        and (d.get("date_annonce") or d.get("date_detachement") or d["date_paiement"]) <= seance
    ]
    if not connus:
        return None
    dernier = max(connus, key=lambda d: d["exercice"])
    if dernier.get("net") is None or dernier["devise"] != "FCFA":
        return INCONNU
    return dernier["net"] * dernier["facteur_ajustement"]


def comparer(valeurs: pd.Series, secteurs: pd.Series) -> pd.DataFrame:
    """Compare chaque société à la médiane de son secteur : ``mediane``, ``groupe`` et ``points``.

    S'il manque des sociétés au secteur, ou si sa médiane n'est pas positive, le groupe s'élargit à
    toutes les sociétés hors services financiers. Une société financière reste avec les siennes.
    """
    lignes = {}
    for ticker, secteur in secteurs.items():
        groupe, pairs = secteur, valeurs[secteurs == secteur].dropna()
        if secteur != FINANCE and (len(pairs) < SOCIETES_MIN or pairs.median() <= 0):
            groupe, pairs = HORS_FINANCE, valeurs[secteurs != FINANCE].dropna()
        mediane = pairs.median()
        points = 50 * valeurs[ticker] / mediane if mediane > 0 else INCONNU
        lignes[ticker] = {"mediane": mediane, "groupe": groupe, "points": points}
    tableau = pd.DataFrame.from_dict(lignes, orient="index")
    tableau["points"] = tableau["points"].clip(0, 100)
    return tableau


def _per(rendement: float) -> float | None:
    return 100 / rendement if rendement > 0 else None


def noter(mesures: pd.DataFrame, secteurs: pd.Series) -> pd.DataFrame:
    """Note des comptes et son détail, par titre.

    Parameters
    ----------
    mesures : DataFrame
        Une colonne par critère de ``POIDS``, indexée par ticker.
    secteurs : Series
        Secteur de chaque titre.

    Returns
    -------
    DataFrame
        ``note_comptes`` (None si trop de critères manquent), ``couverture`` (poids des critères
        disponibles, sur 100) et ``criteres`` : valeur, médiane, groupe comparé et points.
    """
    criteres: dict[Any, dict[str, Any]] = {ticker: {} for ticker in mesures.index}
    for critere in POIDS:
        for ticker, ligne in comparer(mesures[critere], secteurs).iterrows():
            if pd.isna(ligne["points"]):
                continue
            valeur, mediane = mesures.loc[ticker, critere], ligne["mediane"]
            if critere == "prix":
                valeur, mediane = _per(valeur), _per(mediane)
            criteres[ticker][critere] = {**ligne, "valeur": valeur, "mediane": mediane}
    lignes = {}
    for ticker, connus in criteres.items():
        couverture = sum(POIDS[c] for c in connus)
        total = sum(POIDS[c] * detail["points"] for c, detail in connus.items())
        lignes[ticker] = {
            "note_comptes": round(total / couverture, 1) if couverture >= COUVERTURE_MIN else None,
            "couverture": couverture,
            "criteres": connus,
        }
    return pd.DataFrame.from_dict(lignes, orient="index")


def noter_comptes(db: Database, seance: datetime, tickers: Iterable[str]) -> pd.DataFrame:
    """Note des comptes des titres demandés, au cours de ``seance``.

    Les titres sans secteur connu ne sont pas notés. Les médianes portent sur les titres demandés.

    Returns
    -------
    DataFrame
        Par ticker, ``note_comptes`` et ``comptes`` (exercice, couverture et critères).
    """
    demandes = {"ticker": {"$in": list(tickers)}}
    secteurs = pd.Series(
        {d["ticker"]: d["secteur"] for d in db["instruments"].find(demandes) if d.get("secteur")},
        dtype=object,
    )
    fiches = {(f["ticker"], f["exercice"]): f for f in db["fundamentals"].find(demandes)}
    references = {t: f for (t, _), f in fiches.items() if f["reference"]}
    dividendes: dict[str, list[Fiche]] = {}
    for d in db["dividends"].find(demandes):
        dividendes.setdefault(d["ticker"], []).append(d)

    mesures = {}
    for ticker, secteur in secteurs.items():
        seances = {"ticker": ticker, "date": {"$lte": seance}}
        derniere = db["ohlcv_daily"].find_one(seances, sort=[("date", DESCENDING)])
        premiere = db["ohlcv_daily"].find_one(seances, sort=[("date", ASCENDING)])
        if derniere is None or premiere is None:
            continue
        dividende = dernier_dividende(dividendes.get(ticker, []), seance)
        if dividende is None:
            # Une société introduite depuis peu n'a pas encore eu à verser de dividende.
            dividende = INCONNU if seance - premiere["date"] < TITRE_RECENT else 0.0
        ligne = dict.fromkeys(POIDS, INCONNU)
        ligne["dividende"] = 100 * dividende / derniere["close"]
        fiche = references.get(ticker)
        if fiche and seance.year - fiche["exercice"] <= AGE_COMPTES_MAX:
            ancienne = fiches.get((ticker, fiche["exercice"] - ANNEES_CROISSANCE), {})
            ligne |= mesurer_comptes(fiche, ancienne, secteur == FINANCE)
            # Le bénéfice par action que la BRVM retient, sinon celui des comptes publiés.
            bnpa = fiche.get("bnpa_boc") or fiche.get("bnpa")
            if bnpa is not None:
                ligne["prix"] = 100 * bnpa / derniere["close"]
        mesures[ticker] = ligne
    if not mesures:
        return pd.DataFrame(columns=["note_comptes", "comptes"])

    tableau = pd.DataFrame.from_dict(mesures, orient="index")
    notes = noter(tableau, secteurs[tableau.index])
    notes["comptes"] = [
        {
            "exercice": references[ticker]["exercice"] if ticker in references else None,
            "couverture": ligne["couverture"],
            "criteres": ligne["criteres"],
        }
        for ticker, ligne in notes.iterrows()
    ]
    return notes[["note_comptes", "comptes"]]
