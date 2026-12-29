"""Schémas de données de marché (Pydantic)."""

from __future__ import annotations

from datetime import date as Date
from datetime import datetime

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
    variation_annee_pct: float | None = None  # absente la première année de cotation
    dernier_dividende_net: float | None = None
    dernier_dividende_date: datetime | None = None
    per: float | None = None  # calculé par la BRVM, absent si la société est en perte

    @field_validator("ticker")
    @classmethod
    def _normalise_ticker(cls, value: str) -> str:
        return value.strip().upper()

    @property
    def variation_recalculee_pct(self) -> float:
        """Variation jour recalculée depuis les cours bruts (clôture / cours précédent)."""
        return (self.cloture / self.cours_precedent - 1) * 100


class Bond(BaseModel):
    """Fiche obligataire d'une séance (Bulletin Officiel de la Cote, pages obligations).

    Le taux de coupon et l'année d'échéance sont extraits du titre
    (« ETAT DU MALI 6,20 % 2022-2029 »). Le rating (Bloomfield/WARA) n'est pas dans le BOC ;
    la duration se calcule ensuite depuis ces champs (voir DECISIONS.md).
    """

    date: Date
    code: str
    titre: str
    type: str | None = None  # souveraine / classique / entreprise / fctc
    taux_coupon_pct: float | None = None
    maturite: int | None = None  # année d'échéance
    valeur_nominale: float | None = None
    periode: str | None = None  # A (annuel) / S (semestriel) / T (trimestriel)
    prochain_coupon: str | None = None  # date brute (ex. « 9-déc.-26 »)
    amortissement: str | None = None  # AC / ACD


class DailyBar(BaseModel):
    """Barre OHLCV journalière — série temporelle d'analyse (backfill historique).

    Distincte de StockQuote (bulletin BOC) : pas de valeur transigée ni de variation,
    mais un vrai plus-haut / plus-bas (fiable à partir de ~2014, voir DECISIONS.md).
    ``haut_bas_fiable`` vaut False pour les barres tirées du BOC, qui ne publie ni haut ni
    bas : la fourchette est alors réduite à l'ouverture et à la clôture.
    """

    date: Date
    ticker: str = Field(min_length=2, max_length=10)  # actions (2-6) ou indices (ex. BRVM-TEL)
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    volume: float = Field(ge=0)
    haut_bas_fiable: bool = True

    @field_validator("ticker")
    @classmethod
    def _normalise_ticker(cls, value: str) -> str:
        return value.strip().upper()
