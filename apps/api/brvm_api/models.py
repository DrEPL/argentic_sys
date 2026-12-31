"""Schémas de réponse de l'API (Pydantic)."""

from __future__ import annotations

from datetime import date as Date
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

FamilleAvis = Literal[
    "dividende",
    "assemblee",
    "comptes",
    "notation",
    "capital",
    "cotation",
    "marche",
    "societe",
    "autre",
]


class StockSummary(BaseModel):
    ticker: str
    nom: str | None = None
    secteur: str | None = None
    flottant_pct: float | None = None
    statut: str = "cote"  # cote, suspendu ou radie
    statut_depuis: Date | None = None
    date_score: Date | None = None  # séance du Safety Score et de la note des comptes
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
    nombre_actions: int | None = None
    metrics: dict | None = None
    comptes: NoteComptes | None = None
    statuts: list[StatutPeriode] = []
    operations: list[OperationTitre] = []
    notations: list[Notation] = []
    history: list[OhlcvBar] = []


class Indicateurs(BaseModel):
    """Indicateurs techniques d'une séance, vides tant que l'historique est trop court."""

    date: Date
    rsi14: float | None = None
    macd: float | None = None
    macd_signal: float | None = None
    macd_histogramme: float | None = None
    bollinger_bas: float | None = None
    bollinger_moyenne: float | None = None
    bollinger_haut: float | None = None
    ema20: float | None = None
    ema50: float | None = None
    ema200: float | None = None
    zscore252: float | None = None
    obv: float | None = None
    # Vides aussi quand le plus haut et le plus bas de la séance ne sont pas fiables.
    stoch_k: float | None = None
    stoch_d: float | None = None
    adx14: float | None = None
    atr14: float | None = None


class Justesse(BaseModel):
    """Part des cours passés qui ont fini dans leur fourchette (0,9 attendu), sur un an."""

    date: Date  # réglage des bornes, une fois par semaine
    previsions: int
    dedans: float
    sous: float
    sur: float


class Prevision(BaseModel):
    """Volatilité attendue et scénarios de prix à un horizon, sans objectif de cours."""

    horizon: int  # séances de marché
    volatilite: float  # annualisée : 0,25 pour 25 %
    volatilite_historique: float  # sur un an
    methode: str  # garch, ou historique pour un titre trop peu coté
    prix_5: float  # scénario bas : le cours finit plus bas 5 fois sur 100
    prix_50: float  # cours du jour
    prix_95: float  # scénario haut : le cours finit plus haut 5 fois sur 100
    justesse: Justesse | None = None


class Previsions(BaseModel):
    ticker: str
    date: Date
    previsions: list[Prevision]


class Exercice(BaseModel):
    """Comptes annuels, en millions de FCFA, sauf le bénéfice par action et les ratios."""

    exercice: int
    ca: float | None = None  # produit net bancaire pour une banque
    resultat_net: float | None = None
    ebit: float | None = None
    ebitda: float | None = None
    charges_exploitation: float | None = None
    capitaux_propres: float | None = None
    dette_nette: float | None = None
    tresorerie: float | None = None
    total_bilan: float | None = None
    depots_clientele: float | None = None
    credits_clientele: float | None = None
    cout_du_risque: float | None = None
    ratio_de_solvabilite: float | None = None  # %
    bnpa: float | None = None  # bénéfice net par action, en FCFA
    releve_le: Date | None = None
    # Dernier exercice publié seulement.
    per: float | None = None  # au cours du ``date_cours``, avec ``bnpa``
    date_cours: Date | None = None
    per_boc: float | None = None  # imprimé par la BRVM, parfois sur d'autres comptes (IFRS)
    bnpa_boc: float | None = None
    confirme: bool | None = None  # les deux bénéfices par action concordent


class Dividende(BaseModel):
    """Dividende d'un exercice, par action. Le net est celui d'une personne physique."""

    ticker: str
    nom: str | None = None
    exercice: int
    devise: str  # FCFA ou USD_CENT ; brut et net sont les montants de l'époque
    brut: float | None = None
    taux_retenue_pct: float | None = None
    net: float | None = None
    net_ajuste: float | None = None  # par action d'aujourd'hui, après les fractionnements
    rendement_pct: float | None = None  # net / dernier cours avant le détachement
    montant_non_verifie: float | None = None  # brut ou net, la source ne le dit pas
    origine_montant: str  # avis, boc ou calendrier
    confirme: bool | None = None  # par le bulletin ; vide s'il n'en parle pas
    net_boc: float | None = None
    date_annonce: Date | None = None
    date_detachement: Date | None = None
    date_paiement: Date
    anomalies_dates: list[str] = []
    document: str | None = None


class Avis(BaseModel):
    """Avis officiel publié par la BRVM."""

    ticker: str | None = None  # vide pour un avis qui concerne tout le marché
    emetteur: str | None = None
    famille: str
    categorie: str
    titre: str
    published_at: Date | None = None  # inconnue pour quelques avis anciens
    date_effet: Date | None = None  # assemblée, détachement, paiement, fractionnement
    annee: int
    exercice: int | None = None
    numero: str | None = None
    document: str | None = None


class BondItem(BaseModel):
    code: str
    date: Date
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
    note: float | None = None  # risque de non-remboursement, sur 100 (100 = plus sûr)
    motif: str | None = None  # raison de l'absence de note
    risque_defaut_pct: float | None = None  # ordre de grandeur, d'ici l'échéance
    note_ancienne: bool | None = None  # la note d'agence a plus de deux ans


class IndexItem(BaseModel):
    code: str
    close: float | None = None
    date: Date | None = None


class ScorePoint(BaseModel):
    date: Date
    safety_score: float
    fiabilite: float | None = None
    lecture_incomplete: bool | None = None


class NoteRetenue(BaseModel):
    """Note d'agence qui a servi à la note de risque."""

    agence: str
    echelle: str | None = None
    long_terme: str
    date: Date


class BondDetail(BondItem):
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
    niveau: str | None = None  # note d'agence retenue, sur l'échelle de S&P
    origine: str | None = None  # à qui elle appartient : obligation, garant ou emetteur
    agences: list[NoteRetenue] = []
    vie_moyenne: float | None = None  # années avant que le capital soit rendu, en moyenne
    seances_suivies: int | None = None  # sur un an
    seances_echangees: int | None = None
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
