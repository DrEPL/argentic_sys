"""Jours sans séance à la BRVM (F01-04) : week-ends, jours fériés et fermetures annoncées.

Les fêtes musulmanes et les fermetures exceptionnelles changent chaque année. Leur date vient des
avis de la BRVM (« Rappel, 15 novembre 2024, jour férié ») ou, quand l'avis ne la donne pas, de
``FERIES_CONSTATES``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date as Date
from datetime import datetime
from typing import Any

from pymongo.database import Database

from .boc import MOIS

FERIES_FIXES = {(1, 1), (5, 1), (8, 7), (8, 15), (11, 1), (12, 25)}  # (mois, jour)
# Lundi de Pâques, Ascension et lundi de Pentecôte, en jours après le dimanche de Pâques.
FERIES_DE_PAQUES = {1, 39, 50}
# Fermetures sans avis daté. Le dépôt public y répète la séance précédente, indice compris.
FERIES_CONSTATES = {
    Date(2015, 2, 9),  # victoire de la Côte d'Ivoire à la CAN
    Date(2015, 7, 14),  # lendemain de la nuit du destin
    Date(2015, 7, 17),  # Korité
    Date(2015, 9, 24),  # Tabaski
    Date(2015, 12, 24),  # Mawlid
    Date(2016, 5, 2),  # lendemain du 1er mai, un dimanche
    Date(2016, 7, 6),  # Korité
    Date(2016, 8, 8),  # lendemain du 7 août, un dimanche
    Date(2016, 9, 12),  # Tabaski
    Date(2016, 12, 12),  # Mawlid
    Date(2017, 6, 22),  # lendemain de la nuit du destin
    Date(2017, 9, 1),  # Tabaski
    Date(2020, 10, 29),  # Mawlid
    Date(2021, 5, 12),  # Korité
    Date(2022, 4, 28),  # lendemain de la nuit du destin
    Date(2024, 2, 12),  # victoire de la Côte d'Ivoire à la CAN
    Date(2025, 3, 27),  # lendemain de la nuit du destin
    Date(2026, 3, 20),  # Korité
    Date(2026, 5, 27),  # Tabaski
}

# « 15 novembre 2024 », « 1er mai », « Lundi 6 et mardi 7 août »
_JOURS_RE = re.compile(
    rf"(?:(\d{{1,2}}) et \w+ )?(\d{{1,2}})(?:er)?\s+({'|'.join(MOIS)})", re.IGNORECASE
)


def paques(annee: int) -> Date:
    """Dimanche de Pâques (algorithme de Butcher)."""
    a, (b, c) = annee % 19, divmod(annee, 100)
    d, e = divmod(b, 4)
    h = (19 * a + b - d - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    i, k = divmod(c, 4)
    n = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * n) // 451
    mois, jour = divmod(h + n - 7 * m + 114, 31)
    return Date(annee, mois, jour + 1)


def lire_fermetures(avis: Iterable[dict[str, Any]]) -> set[Date]:
    """Jours fériés annoncés dans les titres d'avis.

    L'année écrite manque parfois, ou est fausse : c'est la plus proche de la publication qui
    compte. Une fermeture seulement « probable » n'est pas retenue.
    """
    fermes: set[Date] = set()
    for a in avis:
        publication: datetime | None = a["published_at"]
        if publication is None or "probable" in a["titre"]:
            continue
        for *jours, nom in _JOURS_RE.findall(a["titre"]):
            mois = MOIS.index(nom.lower()) + 1
            for jour in filter(None, jours):
                annees = range(publication.year - 1, publication.year + 2)
                dates = [Date(annee, mois, int(jour)) for annee in annees]
                fermes.add(min(dates, key=lambda d: abs(d - publication.date())))
    return fermes


def charger_fermetures(db: Database) -> set[Date]:
    """Jours fériés que les règles fixes ne donnent pas : ceux des avis et ceux constatés."""
    return FERIES_CONSTATES | lire_fermetures(
        db["corporate_events"].find({"categorie": "market_closed"})
    )


def est_ferme(jour: Date, fermetures: set[Date]) -> bool:
    """Vrai si la BRVM n'a pas tenu de séance ce jour-là."""
    return (
        jour.weekday() > 4
        or (jour.month, jour.day) in FERIES_FIXES
        or (jour - paques(jour.year)).days in FERIES_DE_PAQUES
        or jour in fermetures
    )
