"""API REST BRVM·AI — données de marché, Safety Score, obligations, indices.

Socle de lecture (CDC §4.1, couche L4), et comptes dans ``auth.py``. WebSocket et rate-limiting
(§3.3) : phases ultérieures. Documentation interactive auto-générée sur ``/docs``.

Les collections sont stockées par jour ; les endpoints « instantanés » (`/stocks`,
`/bonds`, `/market`) acceptent `?date=AAAA-MM-JJ` et renvoient l'état de la séance la plus
récente à cette date (ou la plus récente disponible si le paramètre est omis).
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import defaultdict
from datetime import date as Date
from datetime import datetime, timedelta
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pymongo import ASCENDING, DESCENDING
from pymongo.database import Database

from . import auth
from .db import get_db
from .models import (
    Avis,
    BondDetail,
    BondItem,
    DataStatus,
    Dividende,
    Exercice,
    FamilleAvis,
    IndexItem,
    Indicateurs,
    Justesse,
    MarketSummary,
    MoverItem,
    Notation,
    OhlcvBar,
    OperationTitre,
    Prevision,
    Previsions,
    ScorePoint,
    StatutPeriode,
    StockDetail,
    StockSummary,
    TauxChange,
)

app = FastAPI(
    title="BRVM·AI API",
    version="0.2.0",
    description="Données de marché BRVM, scores, prévisions de risque, dividendes et avis.",
)
app.include_router(auth.router)


@app.exception_handler(RequestValidationError)
def _saisie_invalide(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Erreur 422 de FastAPI, sans ce qui a été saisi : ce peut être un mot de passe."""
    erreurs = [{cle: erreur[cle] for cle in ("type", "loc", "msg")} for erreur in exc.errors()]
    return JSONResponse({"detail": erreurs}, status_code=422)


RECUL_COURS = timedelta(days=30)  # au-delà, un cours est trop ancien pour un rendement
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


def _as_of(db: Database, collection: str, requested: Date | None, **filtre: Any) -> Any | None:
    """Date effective : la plus récente <= `requested` (ou la plus récente si None)."""
    query = dict(filtre)
    if requested is not None:
        end = datetime(requested.year, requested.month, requested.day, 23, 59, 59)
        query["date"] = {"$lte": end}
    doc = db[collection].find_one(query, sort=[("date", DESCENDING)])
    return doc["date"] if doc else None


def _scores_as_of(db: Database, requested: Date | None = None) -> dict[str, dict]:
    day = _as_of(db, "risk_scores", requested)
    if day is None:
        return {}
    return {d["ticker"]: d for d in db["risk_scores"].find({"date": day}, {"_id": 0})}


def _score(doc: dict) -> dict[str, Any]:
    return {k: doc[k] for k in _SCORE_KEYS if k in doc}


def _instrument(db: Database, ticker: str) -> dict[str, Any]:
    """Fiche d'un titre. Une erreur 404 évite de confondre titre inconnu et absence de données."""
    fiche = db["instruments"].find_one({"ticker": ticker.upper()}, {"_id": 0})
    if fiche is None:
        raise HTTPException(status_code=404, detail=f"Titre inconnu : {ticker.upper()}")
    return fiche


def _periode(debut: Date | None, fin: Date | None) -> dict[str, datetime]:
    """Filtre MongoDB d'une période, bornes comprises. Vide sans borne."""
    bornes = {"$gte": debut, "$lte": fin}
    return {op: datetime(j.year, j.month, j.day) for op, j in bornes.items() if j is not None}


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


def _rendements(
    db: Database, dividendes: list[dict], operations: dict[str, list[dict]]
) -> list[float | None]:
    """Rendement net (%) de chaque dividende, sur le dernier cours d'avant son détachement.

    Vide sans montant net en FCFA, ou sans cours dans les ``RECUL_COURS`` jours d'avant.
    """
    jours = [d.get("date_detachement") or d["date_paiement"] for d in dividendes]
    periodes = [
        {"ticker": d["ticker"], "date": {"$gte": jour - RECUL_COURS, "$lt": jour}}
        for d, jour in zip(dividendes, jours, strict=True)
    ]
    cours: dict[str, dict[datetime, float]] = defaultdict(dict)
    if periodes:  # une seule requête, sinon la liste prend plusieurs secondes
        champs = {"ticker": 1, "date": 1, "close": 1}
        for barre in db["ohlcv_daily"].find({"$or": periodes}, champs):
            cours[barre["ticker"]][barre["date"]] = barre["close"]
    rendements: list[float | None] = []
    for d, jour in zip(dividendes, jours, strict=True):
        connus = cours[d["ticker"]]
        veille = max((j for j in connus if jour - RECUL_COURS <= j < jour), default=None)
        if veille is None or d["net"] is None or d["devise"] != "FCFA":
            rendements.append(None)
            continue
        # Le cours en base est ajusté des opérations qui l'ont suivi, le dividende ne l'est pas.
        suivantes = (o for o in operations.get(d["ticker"], []) if o["date"] > veille)
        ajustement = math.prod(o["facteur"] for o in suivantes)
        rendements.append(round(100 * d["net"] * ajustement / connus[veille], 2))
    return rendements


def _seance_obligations(db: Database, requested: Date | None, **filtre: Any) -> Any | None:
    """Dernière séance dont les obligations sont notées ou, à défaut, dont elles sont connues.

    Pendant le batch, les cours d'une séance arrivent quelques minutes avant ses notes.
    """
    return _as_of(db, "bond_scores", requested, **filtre) or _as_of(
        db, "bonds", requested, **filtre
    )


def _obligations(db: Database, seance: datetime, **filtre: Any) -> list[dict[str, Any]]:
    """Obligations d'une séance, avec leur note de risque, de la plus sûre à la moins sûre.

    Celles dont la note d'agence est ancienne viennent ensuite, puis celles sans note.
    """
    filtre["date"] = seance
    notes = {n["code"]: n for n in db["bond_scores"].find(filtre, {"_id": 0})}
    fiches = [notes.get(b["code"], {}) | b for b in db["bonds"].find(filtre, {"_id": 0})]
    return sorted(
        fiches,
        key=lambda f: (
            f.get("note") is None,
            f.get("note_ancienne", False),
            -(f.get("note") or 0),
            f.get("risque_defaut_pct", 0),
            f["code"],
        ),
    )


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
    """Dernier niveau de chaque indice, en une seule requête."""
    dernier = {"close": {"$last": "$close"}, "date": {"$last": "$date"}}
    etapes: list[dict[str, Any]] = [
        {"$sort": {"ticker": 1, "date": 1}},  # l'ordre de l'index : MongoDB saute au dernier jour
        {"$group": {"_id": "$ticker", **dernier}},
        {"$sort": {"_id": 1}},
    ]
    return [IndexItem(code=d["_id"], **d) for d in db["indices_daily"].aggregate(etapes)]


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
            date_score=scores.get(tk, {}).get("date"),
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
        nombre_actions=inst.get("nombre_actions"),
        date_score=score.get("date"),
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


@app.get("/stocks/{ticker}/indicators", response_model=list[Indicateurs])
def stock_indicators(
    ticker: str,
    days: int = Query(90, ge=1, le=10000, description="Nb de séances d'historique"),
    db: Database = Depends(get_db),
) -> list[Indicateurs]:
    """Indicateurs techniques d'une action (des plus anciens aux plus récents)."""
    fiche = _instrument(db, ticker)
    docs = list(
        db["indicators"]
        .find({"ticker": fiche["ticker"]}, {"_id": 0, "ticker": 0})
        .sort("date", DESCENDING)
        .limit(days)
    )
    return [
        Indicateurs(**{k: round(v, 4) if isinstance(v, float) else v for k, v in d.items()})
        for d in reversed(docs)
    ]


@app.get("/stocks/{ticker}/predictions", response_model=Previsions)
def stock_predictions(
    ticker: str,
    date: Date | None = Query(None, description="État au JJ (défaut : le plus récent)"),
    db: Database = Depends(get_db),
) -> Previsions:
    """Volatilité prévue et fourchettes de prix à 5, 20 et 60 séances.

    Ce sont des scénarios, pas des objectifs de cours. `justesse` dit combien de cours ont vraiment
    fini dans leur fourchette sur la dernière année. Un titre suspendu n'a pas de prévision.
    """
    ticker = _instrument(db, ticker)["ticker"]
    jour = _as_of(db, "predictions", date)
    docs = list(db["predictions"].find({"ticker": ticker, "date": jour}).sort("horizon", 1))
    if jour is None or not docs:
        raise HTTPException(status_code=404, detail=f"Pas de prévision pour {ticker}")
    # Les bornes d'une semaine sont réglées à la dernière séance de la semaine d'avant.
    lundi = jour - timedelta(days=jour.weekday())
    reglage = _as_of(db, "calibrations", (lundi - timedelta(days=1)).date())
    justesses = {c["horizon"]: Justesse(**c) for c in db["calibrations"].find({"date": reglage})}
    return Previsions(
        ticker=ticker,
        date=jour,
        previsions=[Prevision(**d, justesse=justesses.get(d["horizon"])) for d in docs],
    )


@app.get("/stocks/{ticker}/fundamentals", response_model=list[Exercice])
def stock_fundamentals(ticker: str, db: Database = Depends(get_db)) -> list[Exercice]:
    """Comptes annuels d'une société, du dernier exercice publié au plus ancien."""
    ticker = _instrument(db, ticker)["ticker"]
    docs = db["fundamentals"].find({"ticker": ticker}, {"_id": 0}).sort("exercice", DESCENDING)
    return [Exercice(**d) for d in docs]


@app.get("/dividends", response_model=list[Dividende])
def list_dividends(
    ticker: str | None = Query(None, description="Filtre par titre"),
    debut: Date | None = Query(None, description="Payés à partir du"),
    fin: Date | None = Query(None, description="Payés jusqu'au"),
    limit: int = Query(50, ge=1, le=500),
    db: Database = Depends(get_db),
) -> list[Dividende]:
    """Dividendes et leur rendement, du paiement le plus récent (ou à venir) au plus ancien."""
    filtre: dict[str, Any] = {}
    if ticker:
        filtre["ticker"] = _instrument(db, ticker)["ticker"]
    if periode := _periode(debut, fin):
        filtre["date_paiement"] = periode
    ordre = [("date_paiement", DESCENDING), ("ticker", ASCENDING)]
    docs = list(db["dividends"].find(filtre, {"_id": 0}).sort(ordre).limit(limit))
    instruments = {i["ticker"]: i for i in db["instruments"].find()}
    operations = {tk: i.get("operations", []) for tk, i in instruments.items()}
    return [
        Dividende(
            **d,
            nom=instruments.get(d["ticker"], {}).get("nom"),
            net_ajuste=None if d["net"] is None else round(d["net"] * d["facteur_ajustement"], 4),
            rendement_pct=rendement,
        )
        for d, rendement in zip(docs, _rendements(db, docs, operations), strict=True)
    ]


@app.get("/notices", response_model=list[Avis])
def list_notices(
    ticker: str | None = Query(None, description="Filtre par titre"),
    famille: FamilleAvis | None = Query(None, description="Filtre par famille d'avis"),
    debut: Date | None = Query(None, description="Publiés ou prenant effet à partir du"),
    fin: Date | None = Query(None, description="Publiés ou prenant effet jusqu'au"),
    limit: int = Query(50, ge=1, le=500),
    db: Database = Depends(get_db),
) -> list[Avis]:
    """Avis officiels de la BRVM avec le lien vers leur PDF, du plus récent au plus ancien.

    Une période retient aussi les avis qui y prennent effet : assemblée, détachement, paiement. Les
    avis sans date de publication connue viennent en dernier.
    """
    filtre: dict[str, Any] = {}
    if ticker:
        filtre["ticker"] = _instrument(db, ticker)["ticker"]
    if famille:
        filtre["famille"] = famille
    if periode := _periode(debut, fin):
        filtre["$or"] = [{"published_at": periode}, {"date_effet": periode}]
    ordre = [("published_at", DESCENDING), ("_id", ASCENDING)]
    return [Avis(**d) for d in db["corporate_events"].find(filtre).sort(ordre).limit(limit)]


@app.get("/bonds", response_model=list[BondItem])
def list_bonds(
    date: Date | None = Query(None, description="État au JJ (défaut : le plus récent)"),
    type: str | None = Query(
        None, description="souveraine, institution, entreprise, fctc, sukuk ou convertible"
    ),
    db: Database = Depends(get_db),
) -> list[BondItem]:
    """Les obligations d'une séance avec leur note de risque, de la plus sûre à la moins sûre.

    Une note d'agence de plus de deux ans fait passer après les autres ; les obligations sans note
    finissent la liste, avec le motif.
    """
    day = _seance_obligations(db, date)
    if day is None:
        return []
    filtre = {"type": type} if type else {}
    return [BondItem(**d) for d in _obligations(db, day, **filtre)]


@app.get("/bonds/{code}", response_model=BondDetail)
def bond_detail(code: str, db: Database = Depends(get_db)) -> BondDetail:
    """Détail d'une obligation, sa note de risque, et ses notes d'agence ou celles de l'émetteur."""
    code = code.upper()
    day = _seance_obligations(db, None, code=code)
    if day is None:
        raise HTTPException(status_code=404, detail=f"Obligation inconnue : {code}")
    doc = _obligations(db, day, code=code)[0]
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
