"""Tests du score de fiabilité des données."""

from __future__ import annotations

import pandas as pd

from brvm_agents.fiabilite import evaluer

CALENDRIER = pd.bdate_range("2025-01-01", periods=300)


def _barres(index: pd.DatetimeIndex, volume: float = 100.0) -> pd.DataFrame:
    return pd.DataFrame({"close": range(100, 100 + len(index)), "volume": volume}, index=index)


def test_serie_complete_note_maximale() -> None:
    note = evaluer(_barres(CALENDRIER), CALENDRIER)
    assert note["score"] == 100 and not note["fragile"]


def test_serie_arretee_devient_fragile() -> None:
    note = evaluer(_barres(CALENDRIER[:150]), CALENDRIER)
    assert note["fragile"]
    assert note["penalites"]["dernier_cours_ancien"] == 30


def test_introduction_recente_penalisee_pour_historique_seulement() -> None:
    note = evaluer(_barres(CALENDRIER[-63:]), CALENDRIER)
    assert note["penalites"]["cours_absents"] == 0
    assert note["penalites"]["historique_court"] == 15


def test_dividende_non_confirme() -> None:
    note = evaluer(_barres(CALENDRIER), CALENDRIER, dividende_confirme=False)
    assert note["score"] == 90 and note["penalites"]["dividende_non_confirme"] == 10


def test_sans_volume() -> None:
    note = evaluer(_barres(CALENDRIER, volume=0.0), CALENDRIER)
    assert note["penalites"]["seances_sans_volume"] == 25
