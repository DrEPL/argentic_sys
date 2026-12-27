"""Tests des indicateurs techniques, comparés à des calculs de référence écrits à la main."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from brvm_agents.indicateurs import calculer


@pytest.fixture
def barres() -> pd.DataFrame:
    rng = np.random.default_rng(7)
    close = 1000 * np.exp(np.cumsum(rng.normal(0, 0.02, 400)))
    index = pd.bdate_range("2024-01-01", periods=400)
    return pd.DataFrame(
        {
            "high": close * (1 + rng.uniform(0, 0.02, 400)),
            "low": close * (1 - rng.uniform(0, 0.02, 400)),
            "close": close,
            "volume": rng.integers(0, 1000, 400).astype(float),
        },
        index=index,
    )


def _wilder_reference(valeurs: list[float]) -> float:
    moyenne = sum(valeurs[:14]) / 14
    for v in valeurs[14:]:
        moyenne = (moyenne * 13 + v) / 14
    return moyenne


def test_rsi_et_atr_de_wilder(barres: pd.DataFrame) -> None:
    c, h, b = (barres[k].tolist() for k in ("close", "high", "low"))
    n = range(1, len(c))
    hausse = _wilder_reference([max(c[i] - c[i - 1], 0) for i in n])
    baisse = _wilder_reference([max(c[i - 1] - c[i], 0) for i in n])
    ecarts = [max(h[i] - b[i], abs(h[i] - c[i - 1]), abs(b[i] - c[i - 1])) for i in n]
    dernier = calculer(barres).iloc[-1]
    assert dernier["rsi14"] == pytest.approx(100 - 100 / (1 + hausse / baisse))
    assert dernier["atr14"] == pytest.approx(_wilder_reference(ecarts))


def test_adx_de_reference(barres: pd.DataFrame) -> None:
    c, h, b = (barres[k].tolist() for k in ("close", "high", "low"))
    tr, plus, moins = [], [], []
    for i in range(1, len(c)):
        monte, descend = h[i] - h[i - 1], b[i - 1] - b[i]
        tr.append(max(h[i] - b[i], abs(h[i] - c[i - 1]), abs(b[i] - c[i - 1])))
        plus.append(monte if monte > descend and monte > 0 else 0.0)
        moins.append(descend if descend > monte and descend > 0 else 0.0)
    dx = []
    for fin in range(14, len(tr) + 1):
        atr = _wilder_reference(tr[:fin])
        di_p = _wilder_reference(plus[:fin]) / atr
        di_m = _wilder_reference(moins[:fin]) / atr
        dx.append(100 * abs(di_p - di_m) / (di_p + di_m))
    assert calculer(barres)["adx14"].iloc[-1] == pytest.approx(_wilder_reference(dx))


def test_bollinger_stochastique_obv(barres: pd.DataFrame) -> None:
    out = calculer(barres).iloc[-1]
    vingt = barres["close"].tail(20).to_numpy()
    assert out["bollinger_haut"] == pytest.approx(vingt.mean() + 2 * vingt.std())
    fen = barres.tail(14)
    attendu = (
        100 * (fen["close"].iloc[-1] - fen["low"].min()) / (fen["high"].max() - fen["low"].min())
    )
    assert out["stoch_k"] == pytest.approx(attendu)
    c, v = barres["close"].tolist(), barres["volume"].tolist()
    assert out["obv"] == pytest.approx(
        sum(v[i] * np.sign(c[i] - c[i - 1]) for i in range(1, len(c)))
    )


def test_haut_bas_non_fiable_laisse_vide(barres: pd.DataFrame) -> None:
    barres["haut_bas_fiable"] = True
    barres.loc[barres.index[-1], "haut_bas_fiable"] = False
    dernier = calculer(barres).iloc[-1]
    assert dernier[["atr14", "adx14", "stoch_k", "stoch_d"]].isna().all()
    assert dernier[["rsi14", "macd", "ema200", "zscore252"]].notna().all()


def test_historique_court_et_cours_fige() -> None:
    index = pd.bdate_range("2026-01-01", periods=30)
    fige = pd.DataFrame({"high": 5.0, "low": 5.0, "close": 5.0, "volume": 0.0}, index=index)
    dernier = calculer(fige).iloc[-1]
    assert dernier["rsi14"] == 50.0
    assert np.isnan(dernier["ema200"]) and np.isnan(dernier["stoch_k"])
