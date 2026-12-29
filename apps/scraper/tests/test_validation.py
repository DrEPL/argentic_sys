"""Tests des contrôles qualité (F01-04)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from brvm_scraper import DailyBar, StockQuote, check_coherence
from brvm_scraper.validation import ecarter


def _quote(cours_precedent: float, cloture: float, variation_jour_pct: float) -> StockQuote:
    return StockQuote(
        date=date(2026, 7, 16),
        ticker="TEST",
        nom="Test",
        cours_precedent=cours_precedent,
        ouverture=cours_precedent,
        cloture=cloture,
        variation_jour_pct=variation_jour_pct,
        volume=1,
        valeur_transigee=1,
        cours_reference=cours_precedent,
        variation_annee_pct=0,
    )


def test_cotation_coherente_sans_anomalie() -> None:
    # 100 -> 102 = +2 % ; variation publiée cohérente.
    assert check_coherence([_quote(100, 102, 2.0)]) == []


def test_variation_incoherente_detectee() -> None:
    # 100 -> 102 = +2 % mais variation publiée -4,55 % (cas type page HTML BRVM).
    anomalies = check_coherence([_quote(100, 102, -4.55)])
    assert len(anomalies) == 1
    assert anomalies[0].ticker == "TEST"
    assert anomalies[0].kind == "variation_incoherente"


def test_tolerance_respectee() -> None:
    # Écart de 0,01 % < tolérance 0,02 -> pas d'anomalie.
    assert check_coherence([_quote(100, 102, 2.01)]) == []


def _barres(*clotures: float) -> list[DailyBar]:
    return [
        DailyBar(
            date=date(2020, 1, 6) + timedelta(days=i),
            ticker="TEST",
            open=c,
            high=c,
            low=c,
            close=c,
            volume=10,
        )
        for i, c in enumerate(clotures)
    ]


@pytest.mark.parametrize(
    ("clotures", "ecartees"),
    [
        ((100, 1000, 101, 102), [1000]),
        ((100, 40, 41, 98), [40, 41]),  # pointe de deux séances, vers le bas
        ((100, 130, 131, 132, 133, 134, 101), [130, 131, 132, 133, 134]),
        ((100, 130, 131, 132, 133, 134, 135, 101), []),  # trop long pour une pointe
        ((100, 130, 122, 101), []),  # le cours revient par paliers
        ((100, 1000, 1010), []),  # pas revenu : fractionnement ou niveau nouveau
        ((1000, 100, 101), []),  # rien avant la première barre pour en juger
        ((100, 124, 100), []),
    ],
)
def test_pointe_isolee_ecartee(clotures: tuple[float, ...], ecartees: list[float]) -> None:
    barres = _barres(*clotures)
    gardees, rejets = ecarter(barres, lambda jour: False)
    assert [r.barre.close for r in rejets] == ecartees
    assert {r.motif for r in rejets} <= {"pointe_isolee"}
    assert gardees == [b for b in barres if b.close not in ecartees]


def test_jour_ferie_et_cours_hors_fourchette_ecartes() -> None:
    # ABIDJAN CATERING, 02/08/2002 : clôture à 125 pour un plus haut à 116.
    veille, ferie, fausse, suivante = _barres(125, 125, 116, 116)
    fausse = fausse.model_copy(update={"close": 125})
    gardees, rejets = ecarter([veille, ferie, fausse, suivante], lambda j: j == ferie.date)
    assert gardees == [veille, suivante]
    assert [(r.barre, r.motif) for r in rejets] == [
        (ferie, "jour_ferie"),
        (fausse, "hors_fourchette"),
    ]
