"""Schémas de données de marché (Pydantic)."""
from __future__ import annotations

from datetime import date as Date

from pydantic import BaseModel, Field, field_validator


class StockQuote(BaseModel):
    """Cotation d'une action pour une séance, issue du Bulletin Officiel de la Cote.

    On ne stocke que des champs bruts ; les grandeurs dérivées (variation) sont
    recalculées, jamais reprises telles quelles de la source (voir DECISIONS.md).
    """

    date: Date
    ticker: str = Field(min_length=2, max_length=6)
    nom: str
    cours_precedent: float = Field(gt=0)
    ouverture: float = Field(gt=0)
    cloture: float = Field(gt=0)
    variation_jour_pct: float
    volume: float = Field(ge=0)
    valeur_transigee: float = Field(ge=0)
    cours_reference: float = Field(gt=0)
    variation_annee_pct: float

    @field_validator("ticker")
    @classmethod
    def _normalise_ticker(cls, value: str) -> str:
        return value.strip().upper()

    @property
    def variation_recalculee_pct(self) -> float:
        """Variation jour recalculée depuis les cours bruts (clôture / cours précédent)."""
        return (self.cloture / self.cours_precedent - 1) * 100


class DailyBar(BaseModel):
    """Barre OHLCV journalière — série temporelle d'analyse (backfill historique).

    Distincte de StockQuote (bulletin BOC) : pas de valeur transigée ni de variation,
    mais un vrai plus-haut / plus-bas (fiable à partir de ~2014, voir DECISIONS.md).
    """

    date: Date
    ticker: str = Field(min_length=2, max_length=10)  # actions (2-6) ou indices (ex. BRVM-TEL)
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    volume: float = Field(ge=0)

    @field_validator("ticker")
    @classmethod
    def _normalise_ticker(cls, value: str) -> str:
        return value.strip().upper()
