"""Tests des fourchettes de prix sur des écarts et des cours simulés."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from brvm_agents.fourchettes import MEMOIRE, appliquer, bornes, couverture


def _rejeu(positions: range, horizon: int = 5, titres: int = 40) -> pd.DataFrame:
    """Écarts suivant une loi normale : 5 % passent sous -1,645 et 5 % au-dessus de 1,645."""
    hasard = np.random.default_rng(0)
    lignes = [
        pd.DataFrame({"position": p, "horizon": horizon, "ecart": hasard.standard_normal(titres)})
        for p in positions
    ]
    return pd.concat(lignes, ignore_index=True)


def test_bornes_et_couverture() -> None:
    rejeu = _rejeu(range(0, 3000, 5))
    reglage = bornes(rejeu, 3000)
    assert reglage.loc[5].tolist() == pytest.approx([-1.645, 1.645], abs=0.06)
    bilan = couverture(rejeu, 2000).loc[5]
    assert bilan["previsions"] == 200 * 40
    assert bilan["dedans"] == pytest.approx(0.9, abs=0.01)
    assert bilan["dedans"] + bilan["sous"] + bilan["sur"] == pytest.approx(1)


def test_bornes_sans_regard_vers_l_avenir() -> None:
    rejeu = _rejeu(range(0, 2000, 5))
    reglage = bornes(rejeu, 1500)
    # Une issue postérieure à la séance, ou plus ancienne que la mémoire, ne compte pas.
    echeance = rejeu["position"] + rejeu["horizon"]
    hors = (echeance > 1500) | (echeance <= 1500 - MEMOIRE)
    pd.testing.assert_frame_equal(
        bornes(rejeu.assign(ecart=rejeu["ecart"].mask(hors, 99)), 1500), reglage
    )
    assert bornes(rejeu.assign(ecart=99.0), 1500).loc[5].tolist() == [99, 99]


def test_couverture_quand_le_marche_change() -> None:
    rejeu = _rejeu(range(0, 2000, 5))
    rejeu.loc[rejeu["position"] >= 1500, "ecart"] *= 3  # mouvements trois fois plus grands
    assert couverture(rejeu, 1000).loc[5, "dedans"] < 0.85


def test_scenarios_de_prix() -> None:
    previsions = pd.DataFrame(
        {"ticker": ["TSTA", "TSTA", "FIGE"], "horizon": [5, 20, 5], "volatilite": [0.3, 0.3, 0.0]}
    )
    calibration = pd.DataFrame({"bas": [-1.4, -1.3], "haut": [1.6, 1.8]}, index=[5, 20])
    prix = appliquer(previsions, pd.Series({"TSTA": 10_000.0, "FIGE": 500.0}), calibration)
    # 0,3 x racine(5 / 252) = 4,23 % de mouvement attendu, puis 8,45 % à 20 séances.
    assert prix["prix_5"].tolist() == pytest.approx([9425, 8960, 500], abs=1)
    assert prix["prix_50"].tolist() == [10_000, 10_000, 500]
    assert prix["prix_95"].tolist() == pytest.approx([10_700, 11_642, 500], abs=1)
