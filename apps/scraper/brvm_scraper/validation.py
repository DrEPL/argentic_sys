"""Contrôles qualité (F01-04) : cohérence des cotations et rejet des barres douteuses.

Une barre écartée n'est jamais remplacée par une valeur estimée. Elle est rangée avec son motif dans
la collection ``lignes_ecartees``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime
from typing import Any

from pymongo import ASCENDING, UpdateOne
from pymongo.database import Database

from .models import DailyBar, StockQuote

# Tolérance entre variation publiée et recalculée, en points de %.
COHERENCE_TOLERANCE_PCT = 0.02

LIGNES_ECARTEES = "lignes_ecartees"
JOUR_FERIE = "jour_ferie"
POINTE = "pointe_isolee"
HORS_FOURCHETTE = "hors_fourchette"
SAUT_POINTE = 0.25  # saut à partir duquel un cours est suspect
RETOUR_POINTE = 0.10  # écart admis entre les cours d'avant et d'après la pointe
DUREE_POINTE = 5  # séances au plus avant le retour au niveau d'avant


@dataclass(frozen=True)
class Anomaly:
    """Anomalie détectée sur une cotation."""

    ticker: str
    kind: str
    detail: str


def check_coherence(
    quotes: list[StockQuote],
    tolerance: float = COHERENCE_TOLERANCE_PCT,
) -> list[Anomaly]:
    """Vérifie que la variation publiée == variation recalculée (clôture / cours précédent).

    C'est ce contrôle qui a disqualifié la page HTML (17/47 cohérents) au profit du
    BOC (1033/1033). Voir DECISIONS.md.
    """
    anomalies: list[Anomaly] = []
    for quote in quotes:
        ecart = abs(quote.variation_jour_pct - quote.variation_recalculee_pct)
        if ecart > tolerance:
            anomalies.append(
                Anomaly(
                    ticker=quote.ticker,
                    kind="variation_incoherente",
                    detail=(
                        f"publiée {quote.variation_jour_pct:+.2f}% vs recalculée "
                        f"{quote.variation_recalculee_pct:+.2f}% (écart {ecart:.2f})"
                    ),
                )
            )
    return anomalies


@dataclass(frozen=True)
class Rejet:
    """Barre écartée d'une série, avec son motif."""

    barre: DailyBar
    motif: str
    detail: str


def _pointe(barres: list[DailyBar], debut: int) -> int:
    """Nombre de barres de la pointe isolée qui commence à ``debut``, 0 s'il n'y en a pas."""
    if debut == 0:
        return 0
    niveau = barres[debut - 1].close
    for duree, barre in enumerate(barres[debut : debut + DUREE_POINTE + 1]):
        ecart = abs(barre.close / niveau - 1)
        if ecart <= RETOUR_POINTE:
            return duree
        if ecart <= SAUT_POINTE:
            return 0
    return 0


def ecarter(
    barres: list[DailyBar], ferme: Callable[[Date], bool]
) -> tuple[list[DailyBar], list[Rejet]]:
    """Retire d'une série triée les barres impossibles, avec leur motif.

    Dans l'ordre : jour sans séance, ouverture ou clôture hors de la fourchette haut-bas, pointe
    isolée. Une pointe est un saut de plus de 25 % qui revient à son niveau d'avant en cinq séances
    au plus : la BRVM limite les variations à 7,5 % par séance, ce ne peut être qu'une erreur.
    """
    possibles: list[DailyBar] = []
    rejets: list[Rejet] = []
    for barre in barres:
        cours = (barre.open, barre.close)
        if ferme(barre.date):
            rejets.append(Rejet(barre, JOUR_FERIE, "la BRVM n'a pas tenu de séance"))
        elif min(cours) < barre.low or max(cours) > barre.high:
            detail = f"ouverture ou clôture hors de {barre.low:g} à {barre.high:g}"
            rejets.append(Rejet(barre, HORS_FOURCHETTE, detail))
        else:
            possibles.append(barre)
    gardees: list[DailyBar] = []
    i = 0
    while i < len(possibles):
        if duree := _pointe(possibles, i):
            detail = f"cours voisins {possibles[i - 1].close:g} et {possibles[i + duree].close:g}"
            rejets += [Rejet(b, POINTE, detail) for b in possibles[i : i + duree]]
            i += duree
        gardees.append(possibles[i])
        i += 1
    return gardees, rejets


def journaliser_rejets(
    db: Database, rejets: list[Rejet], sources: dict[Date, dict[str, Any] | None]
) -> None:
    """Range les barres écartées dans ``lignes_ecartees``, avec la source de chaque date."""
    if not rejets:
        return
    collection = db[LIGNES_ECARTEES]
    collection.create_index([("ticker", ASCENDING), ("date", ASCENDING)], unique=True)
    ops = []
    for r in rejets:
        jour = datetime(r.barre.date.year, r.barre.date.month, r.barre.date.day)
        ligne = r.barre.model_dump(include={"open", "high", "low", "close", "volume"})
        doc = {"motif": r.motif, "detail": r.detail, **ligne, "source": sources[r.barre.date]}
        ops.append(UpdateOne({"ticker": r.barre.ticker, "date": jour}, {"$set": doc}, upsert=True))
    collection.bulk_write(ops, ordered=False)
