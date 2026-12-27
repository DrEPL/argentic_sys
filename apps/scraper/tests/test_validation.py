"""Tests des contrôles de cohérence (F01-04)."""

from __future__ import annotations

from datetime import date

from brvm_scraper import StockQuote, check_coherence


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
