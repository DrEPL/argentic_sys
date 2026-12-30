"""Schémas de réponse de l'API (Pydantic)."""

from __future__ import annotations

from datetime import date as Date
from datetime import datetime

from pydantic import BaseModel


class StockSummary(BaseModel):
    ticker: str
    nom: str | None = None
    secteur: str | None = None
    flottant_pct: float | None = None
    statut: str = "cote"  # cote, suspendu ou radie
    statut_depuis: Date | None = None
    safety_score: float | None = None
    fiabilite: float | None = None  # sur 100 : données et part des métriques disponibles
    lecture_incomplete: bool | None = None  # fiabilité trop basse pour conclure
    note_comptes: float | None = None  # sur 100, None s'il manque trop de critères


class OhlcvBar(BaseModel):
    date: Date
    open: float
    high: float
    low: float
    close: float
    volume: float
    close_usd: float | None = None  # actions seulement


class TauxChange(BaseModel):
    """Cours de référence du dollar en FCFA."""

    date: Date
    fcfa: float


class StatutPeriode(BaseModel):
    """Changement de statut de cotation, avec l'avis officiel quand il est connu."""

    statut: str
    depuis: Date
    avis: str | None = None
    document: str | None = None


class OperationTitre(BaseModel):
    """Opération sur titre à signaler sur le graphique des cours."""

    date: Date
    nature: str
    facteur: float
    titres: float = 1.0
    avis: str | None = None


class Notation(BaseModel):
    agence: str
    echelle: str | None = None  # monnaie locale / devises / régionale
    long_terme: str
    court_terme: str | None = None
    perspective: str | None = None
    date: Date
    fin_validite: Date | None = None
    source: str


class CritereComptes(BaseModel):
    """Un critère de la note des comptes, comparé à la médiane du groupe.

    Rentabilité, solidité et dividende en %, croissance en multiple de la valeur d'il y a quatre
    ans, prix en PER (vide pour une société en perte).
    """

    valeur: float | None = None
    mediane: float | None = None
    groupe: str  # secteur, ou ensemble des sociétés hors services financiers
    points: float  # sur 100 : 50 à la médiane


class NoteComptes(BaseModel):
    exercice: int | None = None
    couverture: float  # poids des critères disponibles, sur 100
    criteres: dict[str, CritereComptes]


class StockDetail(StockSummary):
    metrics: dict | None = None
    comptes: NoteComptes | None = None
    statuts: list[StatutPeriode] = []
    operations: list[OperationTitre] = []
    notations: list[Notation] = []
    history: list[OhlcvBar] = []


class BondItem(BaseModel):
    code: str
    titre: str
    type: str | None = None
    emetteur: str | None = None
    taux_coupon_pct: float | None = None
    maturite: int | None = None
    echeance: Date | None = None
    prochain_coupon: Date | None = None
    cours_reference: float | None = None
    mention: str | None = None  # non_cote ou suspendu : le cours de référence peut être ancien
    rendement_pct: float | None = None
    duration: float | None = None


class IndexItem(BaseModel):
    code: str
    close: float | None = None
    date: Date | None = None


class ScorePoint(BaseModel):
    date: Date
    safety_score: float
    fiabilite: float | None = None
    lecture_incomplete: bool | None = None


class BondDetail(BondItem):
    date: Date
    valeur_nominale: float | None = None
    periode: str | None = None
    amortissement: str | None = None
    cours_jour: float | None = None
    volume: float | None = None
    valeur_transigee: float | None = None
    coupon_couru: float | None = None
    ex_coupon: bool = False
    coupon_net: float | None = None
    duration_modifiee: float | None = None
    notations: list[Notation] = []


class MoverItem(BaseModel):
    ticker: str
    nom: str | None = None
    close: float | None = None
    variation_jour_pct: float | None = None


class DataStatus(BaseModel):
    """État d'un jeu de données au dernier contrôle du batch."""

    jeu: str
    statut: str  # a_jour, en_retard ou incomplet
    donnees_au: Date | None = None
    mis_a_jour: datetime | None = None  # heure UTC
    presents: int | None = None  # couverture ; vide quand elle n'a pas de sens
    attendus: int | None = None
    manquants: list[str]


class MarketSummary(BaseModel):
    date: Date | None = None
    dollar: TauxChange | None = None
    indices: list[IndexItem]
    hausses: list[MoverItem]
    baisses: list[MoverItem]
