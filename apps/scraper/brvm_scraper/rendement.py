"""Échéance, rendement et duration des obligations (F01-05), calculés depuis le BOC.

Le bulletin ne donne ni la date d'échéance ni l'échéancier. La plupart des emprunts suivent la même
règle : deux ans de différé, puis des tranches de capital égales, une par coupon. ``echeances.csv``
donne les autres cas, relevés sur les fiches du dépositaire central (DC/BR). Le capital est rendu
soit en baissant le nominal, soit en remboursant une partie des titres sans que le nominal bouge ;
le calcul est le même.
"""

from __future__ import annotations

import csv
import re
from calendar import monthrange
from datetime import date as Date
from datetime import datetime
from functools import cache
from pathlib import Path

from pymongo import ASCENDING
from pymongo.database import Database

from .models import Bond

MOIS_PAR_PERIODE = {"A": 12, "S": 6, "T": 3}
NOMINAL_EMISSION = 10_000  # nominal de toutes les émissions de la BRVM relevées depuis 2018
DIFFERE_MOIS = 24
# À quelques jours de la fin, un vieux cours donne un rendement annuel démesuré.
JOURS_MIN = 30
_DEBUT = re.compile(r"(20\d\d)\s*[-–]")  # certains titres sont tronqués après l'année d'émission


@cache
def _echeances() -> dict[str, tuple[Date, list[float]]]:
    """Échéance et tranches des emprunts que le bulletin ne suffit pas à décrire (voir README).

    ``tranches`` vaut ``8`` pour huit remboursements égaux, ou les parts successives : ``5+5+30``.
    """
    connues = {}
    with (Path(__file__).parent / "echeances.csv").open(encoding="utf-8") as f:
        for ligne in csv.DictReader(f):
            texte = ligne["tranches"]
            egales = [1.0] * int(texte) if texte.isdigit() else []
            parts = egales or [float(part) for part in texte.split("+") if part]
            connues[ligne["code"]] = (Date.fromisoformat(ligne["echeance"]), parts)
    return connues


def _decaler(jour: Date, mois: int) -> Date:
    annee, rang = divmod(jour.year * 12 + jour.month - 1 + mois, 12)
    return Date(annee, rang + 1, min(jour.day, monthrange(annee, rang + 1)[1]))


def _emission(titre: str) -> int | None:
    m = _DEBUT.search(titre)
    return int(m[1]) if m else None


def echeance(bond: Bond, premier_coupon: Date | None = None) -> Date | None:
    """Date du dernier remboursement.

    Avec deux ou quatre coupons par an, l'année du titre laisse plusieurs dates possibles :
    ``premier_coupon``, celui annoncé à la première cotation, donne la date d'émission.
    """
    if connue := _echeances().get(bond.code):
        return connue[0]
    emission = _emission(bond.titre)
    if not (bond.maturite and emission and bond.prochain_coupon and bond.periode):
        return None
    periode = MOIS_PAR_PERIODE[bond.periode]
    debut = _decaler(premier_coupon or bond.prochain_coupon, -periode)
    while debut.year > emission:
        debut = _decaler(debut, -periode)
    # L'emprunt encore coté après l'année du titre s'arrête au prochain coupon.
    return max(_decaler(debut, 12 * (bond.maturite - debut.year)), bond.prochain_coupon)


def echeancier(bond: Bond, fin: Date) -> list[tuple[Date, float, float]]:
    """Versements à venir pour un titre : date, intérêts bruts, capital."""
    capital, coupon = bond.valeur_nominale, bond.prochain_coupon
    if not (capital and coupon and bond.periode):
        return []
    periode = MOIS_PAR_PERIODE[bond.periode]
    taux = (bond.taux_coupon_pct or 0) / 100 * periode / 12
    if not taux and bond.coupon_net:  # taux variable : le coupon annoncé est supposé se répéter
        taux = bond.coupon_net / capital
    restants = round(((fin.year - coupon.year) * 12 + fin.month - coupon.month) / periode)
    dates = [coupon, *(_decaler(fin, -periode * i) for i in reversed(range(restants)))]
    parts = _tranches(bond, fin, dates)
    parts = [0.0] * (len(dates) - len(parts)) + parts[-len(dates) :]
    versements = []
    for rang, jour in enumerate(dates):
        rembourse = capital * parts[rang] / sum(parts[rang:])
        versements.append((jour, capital * taux, rembourse))
        capital -= rembourse
    return versements


def _tranches(bond: Bond, fin: Date, dates: list[Date]) -> list[float]:
    """Parts de capital rendues aux dernières échéances, dans l'ordre."""
    if bond.amortissement == "IF":
        return [1.0]
    if connue := _echeances().get(bond.code, (fin, []))[1]:
        return connue
    # Capital déjà entamé, ou FCTC marqué AC, remboursé dès le premier coupon.
    fctc = bond.type == "fctc" and bond.amortissement == "AC"
    if fctc or (bond.valeur_nominale or 0) < NOMINAL_EMISSION:
        return [1.0] * len(dates)
    emission = _emission(bond.titre) or fin.year
    premier = _decaler(fin, 12 * (emission - (bond.maturite or fin.year)))
    premier = _decaler(premier, DIFFERE_MOIS + MOIS_PAR_PERIODE[bond.periode or "A"])
    # Dix jours de marge : le bulletin repousse les coupons qui tombent un jour sans séance.
    return [1.0] * max(1, sum((premier - d).days <= 10 for d in dates))


def calculer(bond: Bond, fin: Date) -> dict[str, float]:
    """Rendement actuariel et duration au cours de référence. Vide si une donnée manque.

    Le prix payé comprend le coupon couru, sauf si l'obligation cote déjà sans son coupon.
    """
    if not bond.cours_reference or bond.coupon_couru is None:
        return {}
    if (fin - bond.date).days < JOURS_MIN:
        return {}
    prix = bond.cours_reference + (0 if bond.ex_coupon else bond.coupon_couru)
    flux = []
    for jour, interets, capital in echeancier(bond, fin):
        montant = capital if bond.ex_coupon and jour == bond.prochain_coupon else interets + capital
        if jour >= bond.date:
            flux.append(((jour - bond.date).days / 365, montant))
    if not flux:
        return {}

    def valeur(taux: float) -> float:
        return sum(montant / (1 + taux) ** t for t, montant in flux)

    bas, haut = -0.9, 10.0
    if not valeur(haut) < prix < valeur(bas):
        return {}
    while haut - bas > 1e-9:
        milieu = (bas + haut) / 2
        bas, haut = (milieu, haut) if valeur(milieu) > prix else (bas, milieu)
    duration = sum(t * montant / (1 + bas) ** t for t, montant in flux) / prix
    return {
        "rendement_pct": round(bas * 100, 2),
        "duration": round(duration, 2),
        "duration_modifiee": round(duration / (1 + bas), 2),
    }


def completer(db: Database, bonds: list[Bond]) -> list[Bond]:
    """Ajoute l'échéance, le rendement et la duration aux fiches d'une séance."""
    premiers = db["bonds"].aggregate(
        [
            {"$match": {"code": {"$in": [b.code for b in bonds]}}},
            {"$sort": {"date": ASCENDING}},
            {"$group": {"_id": "$code", "coupon": {"$first": "$prochain_coupon"}}},
        ]
    )
    coupons = {d["_id"]: d["coupon"] for d in premiers if isinstance(d["coupon"], datetime)}
    completes = []
    for bond in bonds:
        premier = coupons.get(bond.code)
        fin = echeance(bond, premier.date() if premier else None)
        if fin:
            champs = {"echeance": fin, "maturite": fin.year, **calculer(bond, fin)}
            bond = bond.model_copy(update=champs)
        completes.append(bond)
    return completes
