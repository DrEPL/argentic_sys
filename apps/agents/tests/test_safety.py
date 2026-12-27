"""Test de l'orientation et de la robustesse du Safety Score (sans base)."""

from __future__ import annotations

import pandas as pd

from brvm_agents.safety import safety_scores


def test_orientation_du_score() -> None:
    metrics = pd.DataFrame(
        {
            "volatilite": [0.10, 0.30, 0.90],
            "sharpe": [2.0, 0.5, -0.5],
            "var95": [0.02, 0.05, 0.12],
            "max_drawdown": [0.05, 0.20, 0.60],
            "liquidite": [1e9, 1e7, 1e5],
            "beta": [0.4, 1.0, 1.8],
        },
        index=["SAFE", "MID", "RISKY"],
    )
    scored = safety_scores(metrics)
    assert list(scored.index) == ["SAFE", "MID", "RISKY"]  # SAFE le plus sûr
    assert scored.loc["SAFE", "safety_score"] > scored.loc["RISKY", "safety_score"]
    assert 0 <= scored["safety_score"].min() <= scored["safety_score"].max() <= 100


def test_beta_manquant_neutre() -> None:
    # beta NaN -> sous-score neutre 50, sans casser le calcul.
    metrics = pd.DataFrame(
        {
            "volatilite": [0.1, 0.5],
            "sharpe": [1.0, 0.0],
            "var95": [0.02, 0.08],
            "max_drawdown": [0.05, 0.3],
            "liquidite": [1e8, 1e6],
            "beta": [float("nan"), float("nan")],
        },
        index=["A", "B"],
    )
    scored = safety_scores(metrics)
    assert scored["sub_beta"].tolist() == [50.0, 50.0]
    assert scored["safety_score"].notna().all()
