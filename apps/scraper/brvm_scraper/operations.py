"""Opérations sur titre : fractionnements, attributions gratuites, droits détachés (F01-07).

Une opération change l'échelle des cours sans rien coûter à l'actionnaire. Les cours antérieurs sont
donc multipliés par son ``facteur``, et les volumes par le nombre de titres reçus pour un ancien. Un
dividende exceptionnel est traité de la même façon ; un dividende annuel ne l'est pas.

Les opérations viennent des avis de la BRVM (``corporate_events``). ``OPERATIONS`` complète ceux
dont le titre ne donne pas le rapport, ou dont la date est fausse.

Une opération n'est appliquée à un cours que si le saut correspondant est visible : la source ajuste
elle-même la plupart des opérations, et une série n'est donc jamais ajustée deux fois.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable
from datetime import date as Date
from datetime import datetime, timedelta
from typing import Any, NamedTuple

from pymongo.database import Database

from .horodatage import ecrire
from .models import DailyBar, StockQuote

FRACTIONNEMENT = "fractionnement"
ATTRIBUTION = "attribution_gratuite"
SOUSCRIPTION = "droit_souscription"
EXCEPTIONNEL = "dividende_exceptionnel"


class Operation(NamedTuple):
    """Opération sur titre. ``facteur`` s'applique aux cours antérieurs à ``date``."""

    date: Date
    nature: str
    facteur: float
    titres: float = 1.0  # titres détenus après l'opération pour un titre détenu avant
    avis: str | None = None
    saut: float | None = None  # saut attendu, si un dividende annuel est détaché le même jour


def fractionnement(jour: Date, nouveaux: int, avis: str | None = None) -> Operation:
    return Operation(jour, FRACTIONNEMENT, 1 / nouveaux, nouveaux, avis)


def attribution(jour: Date, nouvelles: int, anciennes: int, avis: str | None = None) -> Operation:
    titres = (nouvelles + anciennes) / anciennes
    return Operation(jour, ATTRIBUTION, 1 / titres, titres, avis)


# Opérations dont l'avis ne donne pas le rapport dans son titre, ou que le registre date mal.
# Rapports, dates et cours théoriques lus dans les avis cités.
OPERATIONS: dict[str, tuple[Operation, ...]] = {
    "BOAB": (attribution(Date(2024, 9, 3), 1, 1, "204-2024"),),
    "BOABF": (attribution(Date(2024, 8, 28), 1, 1, "197-2024"),),
    "BOAM": (
        Operation(Date(2021, 10, 6), SOUSCRIPTION, 1850 / 1980, avis="191-2021"),
        attribution(Date(2024, 8, 28), 1, 2, "196-2024"),
    ),
    "BOAS": (attribution(Date(2024, 8, 29), 1, 2, "200-2024"),),
    "CFAC": (fractionnement(Date(2017, 12, 13), 100, "253-2017"),),
    # Dividendes annuel (1 161,60 F net) et exceptionnel (564,96 F net) détachés le même jour.
    "FTSC": (
        Operation(
            Date(2025, 9, 26), EXCEPTIONNEL, 1 - 564.96 / 3760, avis="230-2025", saut=2035 / 3760
        ),
    ),
    "SAFC": (Operation(Date(2026, 4, 24), SOUSCRIPTION, 3890 / 5505, avis="108-2026"),),
    "SHEC": (fractionnement(Date(2016, 11, 4), 50, "159-2016"),),
    "SIVC": (fractionnement(Date(2017, 12, 21), 10, "264-2017"),),
    "SLBC": (fractionnement(Date(2024, 9, 30), 10, "242-2024"),),
    # Antérieur aux avis du registre : communiqué de Sonatel du 08/11/2012.
    "SNTS": (fractionnement(Date(2012, 11, 23), 10),),
}

FENETRE = timedelta(days=10)  # écart admis entre la date d'un avis et le saut de cours
FENETRE_DOUBLON = timedelta(days=45)  # une opération d'``OPERATIONS`` remplace celle d'un avis
# La BRVM limite la variation d'un cours à 7,5 % par séance, plus l'arrondi des cours.
LIMITE_SEANCE = 0.076
ECART_BOC = 0.02  # arrondi du cours précédent imprimé dans le BOC
# Avant cette date, le dépôt public reprend une autre source : ses volumes n'y tiennent pas compte
# des fractionnements, ni ses cours de celui d'ONATEL.
RACCORD_SOURCE = Date(2018, 2, 5)

_RAPPORT_RE = re.compile(r"(\d+)\D*?\bpour\b\D*(\d+)?")


def lire_operation(avis: dict[str, Any]) -> Operation | None:
    """Opération décrite par un avis de ``corporate_events``, si son titre donne le rapport."""
    if avis["categorie"] not in ("stock_split", "bonus_issue") or not avis["date_effet"]:
        return None
    rapport = _RAPPORT_RE.search(avis["titre"].rsplit(":", 1)[-1])
    if rapport is None:
        return None
    nouvelles, anciennes = int(rapport[1]), int(rapport[2] or 1)
    jour = avis["date_effet"].date()
    if avis["categorie"] == "stock_split":
        return fractionnement(jour, nouvelles, avis["numero"])
    # L'avis donne la date d'enregistrement : le droit est détaché deux séances plus tôt.
    ouvres = (jour - timedelta(days=n) for n in range(1, 5))
    return attribution(
        [j for j in ouvres if j.weekday() < 5][1], nouvelles, anciennes, avis["numero"]
    )


def reunir_operations(avis: Iterable[dict[str, Any]]) -> dict[str, list[Operation]]:
    """Opérations par ticker, de la plus ancienne à la plus récente."""
    operations = {ticker: list(connues) for ticker, connues in OPERATIONS.items()}
    for a in avis:
        operation = lire_operation(a)
        if operation is None or not a["ticker"]:
            continue
        if not any(
            abs(connue.date - operation.date) <= FENETRE_DOUBLON
            for connue in OPERATIONS.get(a["ticker"], ())
        ):
            operations.setdefault(a["ticker"], []).append(operation)
    return {ticker: sorted(liste) for ticker, liste in operations.items()}


def charger_operations(db: Database) -> dict[str, list[Operation]]:
    """Opérations connues, d'après les avis en base et ``OPERATIONS``."""
    return reunir_operations(db["corporate_events"].find({"famille": "capital"}))


def ranger_operations(db: Database) -> int:
    """Copie les opérations de chaque titre dans ``instruments``, pour les graphiques."""
    operations = charger_operations(db)
    db["instruments"].bulk_write(
        [
            ecrire(
                {"ticker": ticker},
                {"operations": [{**o._asdict(), "date": _dt(o.date)} for o in liste]},
                creer=False,
            )
            for ticker, liste in operations.items()
        ],
        ordered=False,
    )
    return sum(len(liste) for liste in operations.values())


def _dt(jour: Date) -> datetime:
    return datetime(jour.year, jour.month, jour.day)


def explique(saut: float, facteur: float, tolerance: float) -> bool:
    """Vrai si une opération de ce facteur explique le rapport entre deux cours qui se suivent."""
    return abs(saut / facteur - 1) <= tolerance < abs(saut - 1)


def _rupture(barres: list[DailyBar], operation: Operation) -> Date | None:
    """Première séance à la nouvelle échelle, ou None si la source a déjà ajusté la série."""
    for avant, apres in zip(barres, barres[1:], strict=False):
        proche = abs(apres.date - operation.date) <= FENETRE
        if (proche or apres.date == RACCORD_SOURCE < operation.date) and explique(
            apres.close / avant.close, operation.saut or operation.facteur, LIMITE_SEANCE
        ):
            return apres.date
    return None


def _volumes_ajustes(volumes: Iterable[float], titres: float) -> bool:
    """Vrai si les volumes sont des multiples de ``titres``, donc déjà ajustés par la source.

    La source arrondit à l'entier inférieur : avec 3 titres pour 2, elle publie 1, 3, 4, 6…
    mais jamais 2 ni 5. Sous 1,05 titre pour un ancien, l'arrondi empêche de trancher et les
    volumes sont gardés.
    """
    echanges = [v for v in volumes if v]
    multiples = sum(math.floor(math.ceil(v / titres - 1e-6) * titres + 1e-6) == v for v in echanges)
    return multiples >= 0.95 * len(echanges)


def ajuster(barres: list[DailyBar], operations: Iterable[Operation]) -> list[DailyBar]:
    """Ramène une série du dépôt public à l'échelle actuelle du titre."""
    barres = sorted(barres, key=lambda b: b.date)
    cours, volumes = [1.0] * len(barres), [1.0] * len(barres)
    deja = 1.0  # titres reçus pour un ancien dont la source tient déjà compte dans ses volumes
    for operation in sorted(operations, reverse=True):
        rupture = _rupture(barres, operation)
        limite = rupture or min(operation.date, RACCORD_SOURCE)
        anciennes = [i for i, b in enumerate(barres) if b.date < limite]
        if rupture is None and _volumes_ajustes(
            (barres[i].volume for i in anciennes), deja * operation.titres
        ):
            deja *= operation.titres
            continue
        for i in anciennes:
            volumes[i] *= operation.titres
            if rupture:
                cours[i] *= operation.facteur
    return [
        b.model_copy(
            update={
                **{champ: getattr(b, champ) * c for champ in ("open", "high", "low", "close")},
                "volume": round(b.volume * v),
            }
        )
        for b, c, v in zip(barres, cours, volumes, strict=True)
    ]


def appliquer(db: Database, ticker: str, operation: Operation, avant: datetime) -> int:
    """Ajuste en base les barres antérieures à ``avant``. Retourne leur nombre.

    Les indicateurs du titre sont effacés : le batch les recalcule alors sur tout l'historique.
    """
    champs: dict[str, Any] = {
        c: {"$multiply": [f"${c}", operation.facteur]} for c in ("open", "high", "low", "close")
    }
    champs["volume"] = {"$round": [{"$multiply": ["$volume", operation.titres]}]}
    champs["updated_at"] = "$$NOW"
    filtre = {"ticker": ticker, "date": {"$lt": avant}}
    modifiees = db["ohlcv_daily"].update_many(filtre, [{"$set": champs}]).modified_count
    db["indicators"].delete_many({"ticker": ticker})
    return modifiees


def ajuster_au_boc(
    db: Database, cotation: StockQuote, veille: float, operations: list[Operation]
) -> Operation | None:
    """Ajuste la série en base si le BOC du jour repart d'un cours changé par une opération.

    ``veille`` est la dernière clôture en base. Retourne l'opération appliquée, ou None.
    """
    saut = cotation.cours_precedent / veille
    for operation in operations:
        if abs(cotation.date - operation.date) <= FENETRE and explique(
            saut, operation.saut or operation.facteur, ECART_BOC
        ):
            appliquer(db, cotation.ticker, operation, _dt(cotation.date))
            return operation
    return None
