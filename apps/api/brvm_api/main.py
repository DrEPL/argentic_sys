"""API REST BRVM·AI — données de marché, Safety Score, obligations, indices.

Socle de lecture (CDC §4.1, couche L4). Auth/WebSocket/rate-limiting (§3.3) : phases
ultérieures. Documentation interactive auto-générée sur ``/docs``.
"""
from __future__ import annotations

from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query
from pymongo import DESCENDING
from pymongo.database import Database

from .db import get_db
from .models import BondItem, IndexItem, OhlcvBar, StockDetail, StockSummary

app = FastAPI(
    title="BRVM·AI API",
    version="0.1.0",
    description="Données de marché BRVM, Safety Score, obligations et indices.",
)

_METRIC_KEYS = ("volatilite", "sharpe", "var95", "max_drawdown", "liquidite", "beta")


def _latest_scores(db: Database) -> dict[str, dict]:
    """Dernier lot de Safety Scores (date de calcul la plus récente)."""
    last = db["risk_scores"].find_one({}, sort=[("date", DESCENDING)])
    if not last:
        return {}
    return {d["ticker"]: d for d in db["risk_scores"].find({"date": last["date"]}, {"_id": 0})}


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


@app.get("/health")
def health(db: Database = Depends(get_db)) -> dict[str, Any]:
    """État de l'API et volumétrie des collections."""
    collections = (
        "ohlcv_daily", "market_data", "indices_daily", "bonds", "instruments", "risk_scores",
    )
    counts = {c: db[c].estimated_document_count() for c in collections}
    return {"status": "ok", "collections": counts}


@app.get("/stocks", response_model=list[StockSummary])
def list_stocks(db: Database = Depends(get_db)) -> list[StockSummary]:
    """Les actions cotées avec leur Safety Score, classées de la plus sûre à la plus risquée."""
    scores = _latest_scores(db)
    instruments = {d["ticker"]: d for d in db["instruments"].find({}, {"_id": 0})}
    summaries = [
        StockSummary(
            ticker=tk,
            nom=instruments.get(tk, {}).get("nom"),
            secteur=instruments.get(tk, {}).get("secteur"),
            flottant_pct=instruments.get(tk, {}).get("flottant_pct"),
            safety_score=scores.get(tk, {}).get("safety_score"),
        )
        for tk in set(scores) | set(instruments)
    ]
    summaries.sort(key=lambda s: (s.safety_score is not None, s.safety_score or 0.0), reverse=True)
    return summaries


@app.get("/stocks/{ticker}", response_model=StockDetail)
def stock_detail(
    ticker: str,
    days: int = Query(90, ge=1, le=2000, description="Nb de séances d'historique"),
    db: Database = Depends(get_db),
) -> StockDetail:
    """Fiche d'une action : Safety Score, métriques de risque et historique récent."""
    ticker = ticker.upper()
    inst = db["instruments"].find_one({"ticker": ticker}, {"_id": 0}) or {}
    score = _latest_scores(db).get(ticker, {})
    docs = list(
        db["ohlcv_daily"].find({"ticker": ticker}, {"_id": 0}).sort("date", DESCENDING).limit(days)
    )
    if not inst and not score and not docs:
        raise HTTPException(status_code=404, detail=f"Titre inconnu : {ticker}")
    metrics = {k: score[k] for k in _METRIC_KEYS if k in score} or None
    return StockDetail(
        ticker=ticker,
        nom=inst.get("nom"),
        secteur=inst.get("secteur"),
        flottant_pct=inst.get("flottant_pct"),
        safety_score=score.get("safety_score"),
        metrics=metrics,
        history=[_to_bar(d) for d in reversed(docs)],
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
    return [_to_bar(d) for d in reversed(docs)]


@app.get("/bonds", response_model=list[BondItem])
def list_bonds(db: Database = Depends(get_db)) -> list[BondItem]:
    """Les obligations de la dernière séance disponible."""
    last = db["bonds"].find_one({}, sort=[("date", DESCENDING)])
    if not last:
        return []
    keys = ("code", "titre", "type", "taux_coupon_pct", "maturite", "prochain_coupon")
    return [
        BondItem(**{k: doc.get(k) for k in keys})
        for doc in db["bonds"].find({"date": last["date"]}, {"_id": 0})
    ]


@app.get("/indices", response_model=list[IndexItem])
def list_indices(db: Database = Depends(get_db)) -> list[IndexItem]:
    """Les indices BRVM avec leur dernier niveau."""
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
