"""Tests du Safety Score sur des séries synthétiques (sans base)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from brvm_agents.safety import (
    ECART_MAX,
    MIN_OBS,
    SEUIL_LECTURE,
    VALEUR_MAX,
    VALEUR_MIN,
    mesurer_liquidite,
    mesurer_risque,
    safety_scores,
)

JOURS = pd.bdate_range("2025-01-01", periods=200)
METRIQUES = pd.DataFrame(
    {
        "volatilite": [0.10, 0.30, 0.90],
        "sharpe": [2.0, 0.5, -0.5],
        "var95": [0.02, 0.05, 0.12],
        "max_drawdown": [0.05, 0.20, 0.60],
        "liquidite": [95.0, 80.0, 40.0],
        "beta": [0.4, 1.0, 1.8],
    },
    index=["SAFE", "MID", "RISKY"],
)
QUALITE = pd.Series({"SAFE": 90.0, "MID": 80.0, "RISKY": 70.0})


def _barres(jours: pd.DatetimeIndex, ecart: float = 0.0, volume: float = 1.0) -> pd.DataFrame:
    return pd.DataFrame(
        {"high": 1000 * (1 + ecart), "low": 1000.0, "close": 1000.0, "volume": volume}, index=jours
    )


def test_orientation_du_score() -> None:
    scored = safety_scores(METRIQUES, QUALITE)
    assert list(scored.index) == ["SAFE", "MID", "RISKY"]  # SAFE le plus sûr
    assert 0 <= scored["safety_score"].min() < scored["safety_score"].max() <= 100
    assert scored["sub_liquidite"].tolist() == [95, 80, 40]  # échelle fixe, pas un rang
    assert scored["fiabilite"].tolist() == [90, 80, 70]
    assert not scored["lecture_incomplete"].any()


def test_metrique_absente_ni_negative_ni_neutre() -> None:
    complet = safety_scores(METRIQUES, QUALITE)
    metriques = METRIQUES.copy()
    metriques.loc["SAFE", "beta"] = float("nan")
    scored = safety_scores(metriques, QUALITE)
    # Le score du titre est la moyenne pondérée de ses cinq autres métriques (85 points sur 95).
    subs = complet.loc["SAFE"]
    attendu = (95 * subs["safety_score"] - 10 * subs["sub_beta"]) / 85
    assert scored.loc["SAFE", "safety_score"] == pytest.approx(attendu, abs=0.11)
    assert np.isnan(scored.loc["SAFE", "sub_beta"])
    assert scored.loc["SAFE", "fiabilite"] == round(90 * 85 / 95, 1)
    assert scored.loc["RISKY", "fiabilite"] == 70


def test_lecture_incomplete_en_fin_de_classement() -> None:
    qualite = pd.Series({"SAFE": SEUIL_LECTURE - 0.1, "MID": float(SEUIL_LECTURE)})
    scored = safety_scores(METRIQUES, qualite)
    # RISKY n'a pas de fiabilité connue.
    assert scored["lecture_incomplete"].to_dict() == {"MID": False, "SAFE": True, "RISKY": True}
    assert scored.index[0] == "MID"


def test_historique_court_sans_mesure_de_risque() -> None:
    cours = pd.Series(np.linspace(100, 120, MIN_OBS), index=JOURS[:MIN_OBS])  # 59 rendements
    assert all(np.isnan(v) for v in mesurer_risque(cours, cours).values())
    cours = pd.Series(np.linspace(100, 120, MIN_OBS + 1), index=JOURS[: MIN_OBS + 1])
    assert not any(np.isnan(v) for v in mesurer_risque(cours, cours).values())


def test_cours_fige_sans_sharpe() -> None:
    fige = pd.Series(100.0, index=JOURS)
    marche = pd.Series(np.linspace(100, 120, len(JOURS)), index=JOURS)
    mesures = mesurer_risque(fige, marche)
    assert mesures["volatilite"] == 0 and np.isnan(mesures["sharpe"])


def test_beta_aux_memes_dates() -> None:
    hasard = np.random.default_rng(0).normal(0, 0.01, len(JOURS))
    marche = pd.Series(100 * np.exp(np.cumsum(hasard)), index=JOURS)
    # Le titre amplifie deux fois l'indice, avec une séance manquante sur trois.
    titre = (marche**2)[np.arange(len(JOURS)) % 3 != 1]
    assert mesurer_risque(titre, marche)["beta"] == pytest.approx(2)


@pytest.mark.parametrize(
    ("valeur", "points"),
    [(VALEUR_MIN / 10, 0), (VALEUR_MIN, 0), (VALEUR_MAX, 50), (VALEUR_MAX * 10, 50)],
)
def test_echelle_de_la_valeur_echangee(valeur: float, points: float) -> None:
    # Cotation à chaque séance : 30 points. Écart au maximum : 0 point.
    barres = _barres(JOURS, ecart=ECART_MAX, volume=valeur / 1000)
    assert mesurer_liquidite(barres, JOURS)["liquidite"] == pytest.approx(points + 30)


def test_seances_sans_echange() -> None:
    # Une séance sur deux sans barre, et une barre sur deux sans volume.
    barres = _barres(JOURS[::2], ecart=0.03, volume=2000)
    barres.loc[barres.index[::2], ["high", "volume"]] = [1000, 0]
    mesures = mesurer_liquidite(barres, JOURS, flottant=1_000_000)
    assert mesures["frequence_cotation"] == 0.25
    assert mesures["valeur_echangee"] == 500_000
    assert mesures["ecart_haut_bas"] == pytest.approx(0.03)  # séances échangées seulement
    assert mesures["rotation_flottant"] == pytest.approx(500 * 252 / 1_000_000)


def test_ecart_sans_haut_ni_bas_fiable() -> None:
    barres = _barres(JOURS, volume=VALEUR_MAX / 1000).assign(haut_bas_fiable=False)
    mesures = mesurer_liquidite(barres, JOURS)
    # Poids recalculés sur la valeur et la fréquence, toutes deux au maximum.
    assert np.isnan(mesures["ecart_haut_bas"]) and np.isnan(mesures["rotation_flottant"])
    assert mesures["liquidite"] == pytest.approx(100)


def test_titre_jamais_echange() -> None:
    assert mesurer_liquidite(_barres(JOURS, volume=0), JOURS)["liquidite"] == 0
