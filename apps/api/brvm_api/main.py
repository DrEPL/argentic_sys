"""API REST BRVM·AI — données de marché, Safety Score, obligations, indices.

Socle de lecture (CDC §4.1, couche L4). Auth/WebSocket/rate-limiting (§3.3) : phases
ultérieures. Documentation interactive auto-générée sur ``/docs``.

Les collections sont stockées par jour ; les endpoints « instantanés » (`/stocks`,
`/bonds`, `/market`) acceptent `?date=AAAA-MM-JJ` et renvoient l'état de la séance la plus
récente à cette date (ou la plus récente disponible si le paramètre est omis).
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import date as Date
from datetime import datetime, timedelta
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query
from pymongo import DESCENDING
from pymongo.database import Database

from .db import get_db
from .models import (
    BondDetail,
    BondItem,
    DataStatus,
    IndexItem,
    MarketSummary,
    MoverItem,
    Notation,
    OhlcvBar,
    OperationTitre,
    ScorePoint,
    StatutPeriode,
    StockDetail,
    StockSummary,
    TauxChange,
)

app = FastAPI(
    title="BRVM·AI API",
    version="0.1.0",
    description="Données de marché BRVM, Safety Score, obligations et indices.",
)

_SCORE_KEYS = ("safety_score", "fiabilite", "lecture_incomplete", "note_comptes")
_METRIC_KEYS = (
    "volatilite",
    "sharpe",
    "var95",
    "max_drawdown",
    "beta",
    "indice_beta",
    "liquidite",
    "valeur_echangee",
    "frequence_cotation",
    "ecart_haut_bas",
    "rotation_flottant",
)


def _as_of(db: Database, collection: str, requested: Date | None) -> Any | None:
    """Date effective : la plus récente <= `requested` (ou la plus récente si None)."""
    query: dict[str, Any] = {}
    if requested is not None:
        end = datetime(requested.year, requested.month, requested.day, 23, 59, 59)
        query = {"date": {"$lte": end}}
    doc = db[collection].find_one(query, sort=[("date", DESCENDING)])
    return doc["date"] if doc else None


def _scores_as_of(db: Database, requested: Date | None = None) -> dict[str, dict]:
    day = _as_of(db, "risk_scores", requested)
    if day is None:
        return {}
    return {d["ticker"]: d for d in db["risk_scores"].find({"date": day}, {"_id": 0})}


def _score(doc: dict) -> dict[str, Any]:
    return {k: doc[k] for k in _SCORE_KEYS if k in doc}


def _rang(titre: StockSummary) -> tuple[bool, bool, float]:
    """Ordre du classement : scores complets, lectures incomplètes, puis titres sans score."""
    note = titre.safety_score
    return note is None, bool(titre.lecture_incomplete), -(note or 0.0)


def _statuts(instrument: dict, requested: Date | None = None) -> list[StatutPeriode]:
    """Changements de statut de cotation connus à la date demandée, du plus ancien au dernier."""
    periodes = [
        StatutPeriode(**{**s, "depuis": s["depuis"].date()}) for s in instrument.get("statuts", [])
    ]
    return [p for p in periodes if requested is None or p.depuis <= requested]


def _statut_actuel(statuts: list[StatutPeriode]) -> dict[str, Any]:
    if not statuts:
        return {}
    return {"statut": statuts[-1].statut, "statut_depuis": statuts[-1].depuis}


def _notations(db: Database, emetteur: str | None) -> list[Notation]:
    """Dernière note de chaque agence, par échelle, de la plus récente à la plus ancienne.

    ``emetteur`` peut être le code d'une obligation qui a sa propre note.
    """
    docs = db["notations"].find({"emetteur": emetteur}, {"_id": 0}).sort("date", DESCENDING)
    dernieres: dict[tuple[str, str | None], Notation] = {}
    for d in docs:
        dernieres.setdefault((d["agence"], d["echelle"]), Notation(**d))
    return list(dernieres.values())


def _to_bar(doc: dict) -> OhlcvBar:
    day = doc["date"]
    return OhlcvBar(
        date=day.date() if hasattr(day, "date") else day,
        open=doc["open"],
        high=doc["high"],
        low=doc["low"],
        close=doc["close"],
        volume=doc["volume"],
    )


def _barres_action(db: Database, docs: list[dict]) -> list[OhlcvBar]:
    """Barres de la plus ancienne à la plus récente, avec la clôture en dollars.

    Le cours du dollar est celui du jour ou, à défaut, le dernier publié avant.
    """
    if not docs:
        return []
    debut = docs[-1]["date"] - timedelta(days=10)
    taux = list(
        db["exchange_rates"].find({"devise": "USD", "date": {"$gte": debut}}).sort("date", 1)
    )
    dates = [t["date"] for t in taux]
    barres = []
    for doc in reversed(docs):
        barre = _to_bar(doc)
        if rang := bisect_right(dates, doc["date"]):
            barre.close_usd = round(barre.close / taux[rang - 1]["fcfa"], 4)
        barres.append(barre)
    return barres


def _indices(db: Database) -> list[IndexItem]:
    items = []
    for code in db["indices_daily"].distinct("ticker"):
        last = db["indices_daily"].find_one(
            {"ticker": code}, {"_id": 0}, sort=[("date", DESCENDING)]
        )
        if last:
            day = last["date"]
            items.append(
                IndexItem(
                    code=code,
                    close=last.get("close"),
                    date=day.date() if hasattr(day, "date") else day,
                )
            )
    return sorted(items, key=lambda i: i.code)


@app.get("/health")
def health(db: Database = Depends(get_db)) -> dict[str, Any]:
    """État de l'API et volumétrie des collections."""
    collections = (
        "ohlcv_daily",
        "market_data",
        "indices_daily",
        "bonds",
        "instruments",
        "risk_scores",
    )
    counts = {c: db[c].estimated_document_count() for c in collections}
    return {"status": "ok", "collections": counts}


@app.get("/data-status", response_model=list[DataStatus])
def data_status(db: Database = Depends(get_db)) -> list[DataStatus]:
    """Date, dernière mise à jour et couverture de chaque jeu de données."""
    return [
        DataStatus(
            **{**d, "jeu": d["_id"], "donnees_au": d["donnees_au"] and d["donnees_au"].date()}
        )
        for d in db["data_status"].find().sort("_id")
    ]


@app.get("/stocks", response_model=list[StockSummary])
def list_stocks(
    date: Date | None = Query(None, description="État au JJ (défaut : le plus récent)"),
    secteur: str | None = Query(None, description="Filtre par secteur"),
    db: Database = Depends(get_db),
) -> list[StockSummary]:
    """Les actions avec Safety Score et note des comptes, de la plus sûre à la plus risquée.

    Les scores en « lecture incomplète » viennent après les autres. Un titre suspendu n'a pas de
    score et finit la liste ; un titre radié n'y est plus.
    """
    scores = _scores_as_of(db, date)
    instruments = {d["ticker"]: d for d in db["instruments"].find({}, {"_id": 0})}
    summaries = [
        StockSummary(
            ticker=tk,
            nom=instruments.get(tk, {}).get("nom"),
            secteur=instruments.get(tk, {}).get("secteur"),
            flottant_pct=instruments.get(tk, {}).get("flottant_pct"),
            **_score(scores.get(tk, {})),
            **_statut_actuel(_statuts(instruments.get(tk, {}), date)),
        )
        for tk in set(scores) | set(instruments)
    ]
    summaries = [s for s in summaries if s.statut != "radie"]
    if secteur:
        summaries = [s for s in summaries if s.secteur and secteur.upper() in s.secteur.upper()]
    summaries.sort(key=_rang)
    return summaries


@app.get("/stocks/{ticker}", response_model=StockDetail)
def stock_detail(
    ticker: str,
    days: int = Query(90, ge=1, le=2000, description="Nb de séances d'historique"),
    db: Database = Depends(get_db),
) -> StockDetail:
    """Fiche d'une action : Safety Score, métriques de risque, note des comptes et historique."""
    ticker = ticker.upper()
    inst = db["instruments"].find_one({"ticker": ticker}, {"_id": 0}) or {}
    score = _scores_as_of(db).get(ticker, {})
    docs = list(
        db["ohlcv_daily"].find({"ticker": ticker}, {"_id": 0}).sort("date", DESCENDING).limit(days)
    )
    if not inst and not score and not docs:
        raise HTTPException(status_code=404, detail=f"Titre inconnu : {ticker}")
    metrics = {k: score[k] for k in _METRIC_KEYS if k in score} or None
    statuts = _statuts(inst)
    return StockDetail(
        ticker=ticker,
        nom=inst.get("nom"),
        secteur=inst.get("secteur"),
        flottant_pct=inst.get("flottant_pct"),
        **_score(score),
        metrics=metrics,
        comptes=score.get("comptes"),
        statuts=statuts,
        operations=[
            OperationTitre(**{**o, "date": o["date"].date()}) for o in inst.get("operations", [])
        ],
        notations=_notations(db, ticker),
        **_statut_actuel(statuts),
        history=_barres_action(db, docs),
    )


@app.get("/stocks/{ticker}/history", response_model=list[OhlcvBar])
def stock_history(
    ticker: str,
    days: int = Query(365, ge=1, le=10000),
    db: Database = Depends(get_db),
) -> list[OhlcvBar]:
    """Historique OHLCV d'une action (des plus anciennes aux plus récentes)."""
    docs = list(
        db["ohlcv_daily"]
        .find({"ticker": ticker.upper()}, {"_id": 0})
        .sort("date", DESCENDING)
        .limit(days)
    )
    if not docs:
        raise HTTPException(status_code=404, detail=f"Pas d'historique pour {ticker.upper()}")
    return _barres_action(db, docs)


@app.get("/stocks/{ticker}/scores", response_model=list[ScorePoint])
def stock_scores(ticker: str, db: Database = Depends(get_db)) -> list[ScorePoint]:
    """Courbe de sûreté : le Safety Score d'une action au fil des calculs."""
    docs = db["risk_scores"].find({"ticker": ticker.upper()}, {"_id": 0}).sort("date", 1)
    points = [
        ScorePoint(
            date=d["date"].date() if hasattr(d["date"], "date") else d["date"],
            **_score(d),
        )
        for d in docs
    ]
    if not points:
        raise HTTPException(status_code=404, detail=f"Pas de score pour {ticker.upper()}")
    return points


@app.get("/bonds", response_model=list[BondItem])
def list_bonds(
    date: Date | None = Query(None, description="État au JJ (défaut : le plus récent)"),
    type: str | None = Query(
        None, description="souveraine, institution, entreprise, fctc, sukuk ou convertible"
    ),
    db: Database = Depends(get_db),
) -> list[BondItem]:
    """Les obligations de la séance la plus récente (ou à une date donnée)."""
    day = _as_of(db, "bonds", date)
    if day is None:
        return []
    query: dict[str, Any] = {"date": day}
    if type:
        query["type"] = type
    return [BondItem(**d) for d in db["bonds"].find(query, {"_id": 0})]


@app.get("/bonds/{code}", response_model=BondDetail)
def bond_detail(code: str, db: Database = Depends(get_db)) -> BondDetail:
    """Détail d'une obligation (dernière séance connue), et ses notes ou celles de l'émetteur."""
    doc = db["bonds"].find_one({"code": code.upper()}, {"_id": 0}, sort=[("date", DESCENDING)])
    if not doc:
        raise HTTPException(status_code=404, detail=f"Obligation inconnue : {code.upper()}")
    notations = _notations(db, doc["code"]) or _notations(db, doc.get("emetteur"))
    return BondDetail(**doc, notations=notations)


@app.get("/indices", response_model=list[IndexItem])
def list_indices(db: Database = Depends(get_db)) -> list[IndexItem]:
    """Les indices BRVM avec leur dernier niveau."""
    return _indices(db)


@app.get("/indices/{code}/history", response_model=list[OhlcvBar])
def index_history(
    code: str,
    days: int = Query(365, ge=1, le=10000),
    db: Database = Depends(get_db),
) -> list[OhlcvBar]:
    """Historique d'un indice (des plus anciens aux plus récents)."""
    docs = list(
        db["indices_daily"]
        .find({"ticker": code.upper()}, {"_id": 0})
        .sort("date", DESCENDING)
        .limit(days)
    )
    if not docs:
        raise HTTPException(status_code=404, detail=f"Indice inconnu : {code.upper()}")
    return [_to_bar(d) for d in reversed(docs)]


@app.get("/market", response_model=MarketSummary)
def market(db: Database = Depends(get_db)) -> MarketSummary:
    """Résumé marché : indices, dollar, plus fortes hausses et baisses de la dernière séance."""
    day = _as_of(db, "market_data", None)
    seance = day.date() if day is not None and hasattr(day, "date") else day
    names = {d["ticker"]: d.get("nom") for d in db["instruments"].find({}, {"_id": 0})}
    movers: list[dict] = []
    if day is not None:
        movers = sorted(
            db["market_data"].find(
                {"date": day}, {"_id": 0, "ticker": 1, "cloture": 1, "variation_jour_pct": 1}
            ),
            key=lambda d: d.get("variation_jour_pct") or 0.0,
            reverse=True,
        )

    def mv(d: dict) -> MoverItem:
        return MoverItem(
            ticker=d["ticker"],
            nom=names.get(d["ticker"]),
            close=d.get("cloture"),
            variation_jour_pct=d.get("variation_jour_pct"),
        )

    dollar = db["exchange_rates"].find_one({"devise": "USD"}, sort=[("date", DESCENDING)])
    return MarketSummary(
        date=seance,
        dollar=TauxChange(**dollar) if dollar else None,
        indices=[i for i in _indices(db) if i.date == seance],  # sans les indices arrêtés
        hausses=[mv(d) for d in movers[:5]],
        baisses=[mv(d) for d in movers[-5:][::-1]],
    )
