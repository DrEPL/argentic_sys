"""Schémas de réponse de l'API (Pydantic)."""

from __future__ import annotations

from datetime import date as Date

from pydantic import BaseModel


class StockSummary(BaseModel):
    ticker: str
    nom: str | None = None
    secteur: str | None = None
    flottant_pct: float | None = None
    safety_score: float | None = None


class OhlcvBar(BaseModel):
    date: Date
    open: float
    high: float
    low: float
    close: float
    volume: float


class StockDetail(StockSummary):
    metrics: dict | None = None
    history: list[OhlcvBar] = []


class BondItem(BaseModel):
    code: str
    titre: str
    type: str | None = None
    taux_coupon_pct: float | None = None
    maturite: int | None = None
    prochain_coupon: str | None = None


class IndexItem(BaseModel):
    code: str
    close: float | None = None
    date: Date | None = None


class ScorePoint(BaseModel):
    date: Date
    safety_score: float


class BondDetail(BondItem):
    valeur_nominale: float | None = None
    periode: str | None = None
    amortissement: str | None = None
    date: Date | None = None


class MoverItem(BaseModel):
    ticker: str
    nom: str | None = None
    close: float | None = None
    variation_jour_pct: float | None = None


class MarketSummary(BaseModel):
    date: Date | None = None
    indices: list[IndexItem]
    hausses: list[MoverItem]
    baisses: list[MoverItem]
