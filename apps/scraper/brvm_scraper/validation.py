"""Contrôles qualité sur les cotations — détection d'anomalies (F01-04)."""

from __future__ import annotations

from dataclasses import dataclass

from .models import StockQuote

# Tolérance entre variation publiée et recalculée, en points de %.
COHERENCE_TOLERANCE_PCT = 0.02


@dataclass(frozen=True)
class Anomaly:
    """Anomalie détectée sur une cotation."""

    ticker: str
    kind: str
    detail: str


def check_coherence(
    quotes: list[StockQuote],
    tolerance: float = COHERENCE_TOLERANCE_PCT,
) -> list[Anomaly]:
    """Vérifie que la variation publiée == variation recalculée (clôture / cours précédent).

    C'est ce contrôle qui a disqualifié la page HTML (17/47 cohérents) au profit du
    BOC (1033/1033). Voir DECISIONS.md.
    """
    anomalies: list[Anomaly] = []
    for quote in quotes:
        ecart = abs(quote.variation_jour_pct - quote.variation_recalculee_pct)
        if ecart > tolerance:
            anomalies.append(
                Anomaly(
                    ticker=quote.ticker,
                    kind="variation_incoherente",
                    detail=(
                        f"publiée {quote.variation_jour_pct:+.2f}% vs recalculée "
                        f"{quote.variation_recalculee_pct:+.2f}% (écart {ecart:.2f})"
                    ),
                )
            )
    return anomalies
