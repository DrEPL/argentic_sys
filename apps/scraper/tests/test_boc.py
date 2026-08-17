"""Tests du parseur BOC sur un bulletin réel (fixture)."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from brvm_scraper import check_coherence, parse_actions
from brvm_scraper.boc import _to_float

FIXTURE = Path(__file__).parent / "fixtures" / "boc_20260716.pdf"
SEANCE = date(2026, 7, 16)


@pytest.fixture(scope="module")
def quotes() -> list:
    return parse_actions(FIXTURE.read_bytes(), SEANCE)


def test_extrait_les_47_actions(quotes: list) -> None:
    assert len(quotes) == 47
    assert len({q.ticker for q in quotes}) == 47  # tickers uniques


def test_toutes_les_cotations_sont_coherentes(quotes: list) -> None:
    # Le BOC est cohérent à 47/47 : variation publiée == variation recalculée.
    assert check_coherence(quotes) == []


def test_valeurs_connues_nestle(quotes: list) -> None:
    ntlc = next(q for q in quotes if q.ticker == "NTLC")
    assert ntlc.cours_precedent == 15930
    assert ntlc.cloture == 16000
    assert ntlc.variation_jour_pct == pytest.approx(0.44, abs=0.01)


def test_pas_de_valeurs_aberrantes(quotes: list) -> None:
    for q in quotes:
        assert q.cloture > 0
        assert q.volume >= 0
        assert q.date == SEANCE


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("15 930", 15930.0), ("0,44 %", 0.44), ("-3,53", -3.53), ("abc", None)],
)
def test_to_float(raw: str, expected: float | None) -> None:
    assert _to_float(raw) == expected
