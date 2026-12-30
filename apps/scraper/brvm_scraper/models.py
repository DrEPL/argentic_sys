"""Schémas de données de marché (Pydantic).

En base, les obligations et les barres portent aussi ``created_at`` et ``updated_at``, posés au
moment de l'écriture (voir ``horodatage.py``).
"""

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

    Le taux et l'année d'échéance viennent du titre (« ETAT DU MALI 6,20 % 2022-2029 »). La date
    d'échéance, le rendement et la duration sont calculés dans ``rendement.py``.
    """

    date: Date
    code: str
    titre: str
    type: str | None = None  # souveraine / institution / entreprise / fctc / sukuk / convertible
    emetteur: str | None = None  # clé de la collection `notations`
    taux_coupon_pct: float | None = None
    maturite: int | None = None  # année d'échéance
    valeur_nominale: float | None = None  # capital restant dû par titre
    cours_reference: float | None = None  # dernier cours connu, parfois ancien
    cours_jour: float | None = None  # None si le titre n'a pas été échangé
    mention: str | None = None  # non_cote / suspendu
    volume: float | None = None
    valeur_transigee: float | None = None
    coupon_couru: float | None = None
    ex_coupon: bool = False  # le prochain coupon reste au vendeur
    periode: str | None = None  # A (annuel) / S (semestriel) / T (trimestriel)
    coupon_net: float | None = None
    prochain_coupon: Date | None = None
    amortissement: str | None = None  # IF / AC / ACD / AD
    echeance: Date | None = None
    rendement_pct: float | None = None  # taux actuariel annuel, avant impôt
    duration: float | None = None  # Macaulay, en années
    duration_modifiee: float | None = None  # baisse du prix en % pour 1 point de rendement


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
