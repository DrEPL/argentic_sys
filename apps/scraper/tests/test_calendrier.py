"""Tests du calendrier des jours sans séance (F01-04)."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from brvm_scraper.calendrier import FERIES_CONSTATES, est_ferme, lire_fermetures, paques


def test_dates_de_paques() -> None:
    attendues = [date(2000, 4, 23), date(2016, 3, 27), date(2024, 3, 31), date(2026, 4, 5)]
    assert [paques(d.year) for d in attendues] == attendues


# Titres réels des avis de la BRVM.
@pytest.mark.parametrize(
    ("titre", "publication", "attendu"),
    [
        (
            "AVIS : Rappel, Vendredi 25 décembre 2026, jour férié",
            datetime(2026, 12, 21),
            {date(2026, 12, 25)},
        ),
        # L'avis de 2023 porte l'année 2022.
        ("Rappel, 01 mai 2022, jour férié", datetime(2023, 4, 25), {date(2023, 5, 1)}),
        ("Rappel, 1er janvier, jour férié", datetime(2025, 12, 29), {date(2026, 1, 1)}),
        (
            "Lundi 6 et mardi 7 août 2018, jours fériés",
            datetime(2018, 8, 2),
            {date(2018, 8, 6), date(2018, 8, 7)},
        ),
        ("Mardi 4 juin 2019, probable jour férié", datetime(2019, 6, 3), set()),
        ("Rappel, lendemain de la nuit du destin, jour férié", datetime(2025, 3, 25), set()),
    ],
)
def test_fermetures_lues_dans_les_avis(
    titre: str, publication: datetime, attendu: set[date]
) -> None:
    assert lire_fermetures([{"titre": titre, "published_at": publication}]) == attendu


@pytest.mark.parametrize(
    ("jour", "ferme"),
    [
        (date(2026, 12, 26), True),  # samedi
        (date(2026, 12, 25), True),
        (date(2026, 4, 6), True),  # lundi de Pâques
        (date(2026, 5, 14), True),  # Ascension
        (date(2026, 5, 25), True),  # lundi de Pentecôte
        (date(2026, 3, 20), True),  # Korité, date constatée
        (date(2026, 8, 25), True),  # annoncée par un avis
        (date(2026, 4, 3), False),  # vendredi saint
        (date(2026, 12, 23), False),
    ],
)
def test_jours_sans_seance(jour: date, ferme: bool) -> None:
    assert est_ferme(jour, FERIES_CONSTATES | {date(2026, 8, 25)}) is ferme
