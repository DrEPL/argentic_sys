"""Collecte du soir : du Bulletin Officiel de la Cote aux séries d'analyse (CDC §4.3.1, étape 1).

La BRVM publie souvent le BOC avec un ou plusieurs jours de retard, parfois dans le désordre. La
collecte cherche donc, à chaque passage, tous les bulletins récents encore manquants, et pas
seulement celui du jour. Pour chacun : validation, cotations (``market_data``), obligations
(``bonds``), séries ``ohlcv_daily`` et ``indices_daily``, puis dividendes annoncés
(``dividends``). Chaque ligne écartée ou suspecte est journalisée avec son motif dans
``data_quality``. La capitalisation du bulletin sert à contrôler le nombre de titres.

Toutes les écritures sont des upserts : une collecte peut être relancée sans risque.
"""

from __future__ import annotations

import logging
from datetime import date as Date
from datetime import datetime, timedelta
from typing import Any

import requests
from pymongo import ASCENDING, DESCENDING, MongoClient, UpdateOne
from pymongo.database import Database

from .backfill import (
    OHLCV_COLLECTION,
    discover_tickers,
    fetch_github,
    parse_ohlcv,
)
from .boc import (
    BOCUnavailableError,
    SiteBRVMError,
    fetch_boc,
    lire_actions,
    lire_capitalisation,
    lire_operations,
    lire_secteurs,
    oublier_boc,
    parse_entete,
)
from .bonds import BONDS_COLLECTION, parse_bonds
from .calendrier import charger_fermetures, est_ferme
from .config import MONGO_COLLECTION_MARKET, MONGO_DB, MONGO_URI
from .dividendes import noter_operations
from .fondamentaux import ecart_capitalisation
from .horodatage import MODIFIE, ecrire, nouvelle
from .indices import INDICES_COLLECTION
from .models import DailyBar, StockQuote
from .operations import LIMITE_SEANCE, ajuster, ajuster_au_boc, charger_operations
from .rendement import completer
from .statuts import actualiser
from .storage import MongoStore, ObjectStore
from .validation import check_coherence

logger = logging.getLogger(__name__)

INDICE_REPERE = "BRVMC"  # écrit en dernier : sa présence marque une séance entièrement collectée
RATTRAPAGE_MAX = 10  # jours ouvrés pendant lesquels un bulletin manquant est recherché
PANNES_MAX = 2  # jours sans réponse du site avant d'arrêter de l'interroger
COUVERTURE_MIN = 0.8  # part des titres de la séance précédente à retrouver dans le BOC
SAUT_MAX = 0.25  # au-delà : fractionnement probable ou erreur (la BRVM limite à 7,5 % par jour)
ECART_PRECEDENT_MAX = 0.005
FENETRE_HAUT_BAS = timedelta(days=30)

Journal = dict[str, list[dict[str, str]]]


class CollecteError(RuntimeError):
    """La collecte ne peut pas produire de données sûres : le batch doit s'arrêter."""


def _dt(day: Date) -> datetime:
    return datetime(day.year, day.month, day.day)


def jours_recents(cible: Date) -> list[Date]:
    """Les ``RATTRAPAGE_MAX`` jours ouvrés qui précèdent ``cible``, et ``cible`` s'il est ouvré."""
    jours = [cible] if cible.weekday() < 5 else []
    maximum = RATTRAPAGE_MAX + len(jours)
    jour = cible
    while len(jours) < maximum:
        jour -= timedelta(days=1)
        if jour.weekday() < 5:
            jours.append(jour)
    return jours[::-1]


def verifier_historique(derniere: Date | None, cible: Date) -> None:
    """Refuse un historique absent, ou trop ancien pour être rattrapé avec les BOC.

    Raises
    ------
    CollecteError
        Avec les commandes de backfill à lancer.
    """
    commande = "lancer `python -m brvm_scraper.backfill` puis `python -m brvm_scraper.indices`"
    if derniere is None:
        raise CollecteError(f"Aucun historique de cours ou d'indice {INDICE_REPERE} : {commande}.")
    if derniere < jours_recents(cible)[0] - timedelta(days=3):  # 3 : un week-end au plus
        raise CollecteError(
            f"Historique arrêté au {derniere.isoformat()}, soit plus de {RATTRAPAGE_MAX} jours "
            f"ouvrés de retard : {commande}."
        )


def seances_collectees(db: Database, jours: list[Date]) -> set[Date]:
    """Parmi ``jours``, ceux dont le BOC est entièrement rangé.

    Le point d'indice est écrit en dernier et porte la référence du bulletin. Un point venu du
    backfill ne compte pas : le BOC, qui fait foi, reste à collecter.
    """
    points = db[INDICES_COLLECTION].find(
        {
            "ticker": INDICE_REPERE,
            "date": {"$gte": _dt(jours[0]), "$lte": _dt(jours[-1])},
            "source.key": {"$regex": "^boc/"},
        }
    )
    return {p["date"].date() for p in points}


def derniere_collecte(db: Database, cible: Date) -> Date | None:
    """Dernière séance, avant ``cible``, présente à la fois en indice et en cours d'actions."""
    avant = {"date": {"$lt": _dt(cible)}}
    tri = [("date", DESCENDING)]
    indice = db[INDICES_COLLECTION].find_one({"ticker": INDICE_REPERE, **avant}, sort=tri)
    action = db[OHLCV_COLLECTION].find_one(avant, sort=tri)
    if indice is None or action is None:
        return None
    derniere: datetime = min(indice["date"], action["date"])
    return derniere.date()


def valider_cotations(quotes: list[StockQuote]) -> tuple[list[StockQuote], Journal]:
    """Sépare les cotations valides des lignes à écarter (F01-04), avec leur motif."""
    journal: Journal = {}
    for anomalie in check_coherence(quotes):
        journal.setdefault(anomalie.ticker, []).append(
            {"motif": anomalie.kind, "detail": anomalie.detail}
        )
    for quote in quotes:
        if abs(quote.cloture / quote.cours_precedent - 1) > SAUT_MAX:
            journal.setdefault(quote.ticker, []).append(
                {
                    "motif": "saut_excessif",
                    "detail": f"{quote.cours_precedent:g} -> {quote.cloture:g} en une séance",
                }
            )
    return [q for q in quotes if q.ticker not in journal], journal


def _verifier_bulletin(db: Database, pdf: bytes, quotes: list[StockQuote], day: Date) -> float:
    """Contrôle le bulletin dans son ensemble. Retourne le niveau du BRVM Composite."""
    imprimee, indices = parse_entete(pdf)
    if imprimee != day:
        raise CollecteError(f"BOC du {day} : date imprimée {imprimee}, bulletin refusé.")
    if INDICE_REPERE not in indices:
        raise CollecteError(f"BOC du {day} : niveau du BRVM Composite introuvable.")

    marche = db[MONGO_COLLECTION_MARKET]
    precedente = marche.find_one({"date": {"$lt": _dt(day)}}, sort=[("date", DESCENDING)])
    veille = list(marche.find({"date": precedente["date"]})) if precedente else []
    if not quotes or len(quotes) < COUVERTURE_MIN * len(veille):
        raise CollecteError(
            f"BOC du {day} : {len(quotes)} cotations lues contre {len(veille)} à la séance "
            "précédente, mise en page probablement modifiée."
        )
    if veille and {(q.ticker, q.cloture, q.volume) for q in quotes} == {
        (d["ticker"], d["cloture"], d["volume"]) for d in veille
    }:
        raise CollecteError(f"BOC du {day} : copie exacte de la séance précédente.")
    return indices[INDICE_REPERE]


def _prolonger_series(
    db: Database, quotes: list[StockQuote], day: Date, source: dict, journal: Journal
) -> int:
    """Ajoute la séance à ``ohlcv_daily``. Le BOC fait foi ; un haut/bas déjà connu est gardé.

    Si un avis annonce une opération sur le titre, les barres antérieures sont d'abord ajustées.
    """
    barres = db[OHLCV_COLLECTION]
    operations = charger_operations(db)
    ops: list[UpdateOne] = []
    for quote in quotes:
        precedente = barres.find_one(
            {"ticker": quote.ticker, "date": {"$lt": _dt(day)}}, sort=[("date", DESCENDING)]
        )
        if precedente:
            if ajustement := ajuster_au_boc(
                db, quote, precedente["close"], operations.get(quote.ticker, [])
            ):
                precedente["close"] = quote.cours_precedent  # écart expliqué en entier
                detail = f"{ajustement.nature}, cours antérieurs x {ajustement.facteur:g}"
                journal.setdefault(quote.ticker, []).append(
                    {"motif": "ajustement", "detail": detail}
                )
            ecart = abs(precedente["close"] / quote.cours_precedent - 1)
            detail = f"série {precedente['close']:g}, BOC {quote.cours_precedent:g}"
            # Le BOC retranche du cours précédent le dividende net détaché dans la journée.
            detache = precedente["close"] - (quote.dernier_dividende_net or 0)
            dividende = abs(detache / quote.cours_precedent - 1) <= ECART_PRECEDENT_MAX
            if ecart > SAUT_MAX and not dividende:
                # Fractionnement non répercuté : prolonger la série fausserait tous les calculs.
                journal.setdefault(quote.ticker, []).append(
                    {"motif": "rupture_de_serie", "detail": detail}
                )
                continue
            if ecart > ECART_PRECEDENT_MAX:
                saut = ecart > LIMITE_SEANCE and not dividende
                motif = "saut_inexplique" if saut else "ecart_cours_precedent"
                journal.setdefault(quote.ticker, []).append({"motif": motif, "detail": detail})
        existante = barres.find_one({"ticker": quote.ticker, "date": _dt(day)}) or {}
        fiable = bool(existante) and existante.get("haut_bas_fiable", True)
        cours = [quote.ouverture, quote.cloture]
        barre = DailyBar(
            date=day,
            ticker=quote.ticker,
            open=quote.ouverture,
            high=max(*cours, existante["high"]) if fiable else max(cours),
            low=min(*cours, existante["low"]) if fiable else min(cours),
            close=quote.cloture,
            volume=quote.volume,
            haut_bas_fiable=fiable,
        )
        doc = barre.model_dump() | {"date": _dt(day), "source": source}
        ops.append(ecrire({"ticker": quote.ticker, "date": _dt(day)}, doc))
    if ops:
        barres.bulk_write(ops, ordered=False)
    return len(ops)


def _journaliser(db: Database, tickers: set[str], day: Date, journal: Journal) -> None:
    """Écrit le journal de la séance (liste vide si rien à signaler) dans ``data_quality``."""
    qualite = db["data_quality"]
    qualite.create_index([("ticker", ASCENDING), ("date", ASCENDING)], unique=True)
    ops = [
        ecrire({"ticker": ticker, "date": _dt(day)}, {"journal": journal.get(ticker, [])})
        for ticker in sorted(tickers | set(journal))
    ]
    if ops:
        qualite.bulk_write(ops, ordered=False)


def collecter_seance(db: Database, objets: ObjectStore, day: Date, pdf: bytes) -> dict[str, Any]:
    """Valide et range le BOC d'une séance dans toutes les collections concernées."""
    brutes, sans_cours = lire_actions(pdf, day)
    composite = _verifier_bulletin(db, pdf, brutes, day)
    quotes, journal = valider_cotations(brutes)
    for ticker, absent in sans_cours.items():
        journal[ticker] = [{"motif": absent.motif, "detail": "aucun cours dans le bulletin"}]
    source = objets.source(objets.save_boc(day, pdf))

    def _store(collection: str, cles: tuple[str, ...] = ("ticker", "date")) -> MongoStore:
        return MongoStore(db_name=db.name, collection=collection, key_fields=cles)

    marche = _store(MONGO_COLLECTION_MARKET)
    marche.save_quotes(quotes, source=source)
    marche.close()
    db["instruments"].bulk_write(
        [
            UpdateOne(
                {"ticker": q.ticker}, {"$setOnInsert": {"nom": q.nom, **nouvelle()}}, upsert=True
            )
            for q in quotes
        ]
        + [
            ecrire({"ticker": t}, {"secteur": s}, creer=False)
            for t, s in lire_secteurs(pdf).items()
        ]
    )
    bonds = completer(db, parse_bonds(pdf, day))
    obligations = _store(BONDS_COLLECTION, ("code", "date"))
    obligations.save_bonds(bonds, source=source)
    obligations.close()

    barres = _prolonger_series(db, quotes, day, source, journal)
    _journaliser(db, {q.ticker for q in brutes}, day, journal)
    a_verifier = noter_operations(db, lire_operations(pdf), _dt(day))
    ecart: str | None = "capitalisation illisible, nombre de titres non contrôlé"
    if capitalisation := lire_capitalisation(pdf):
        cours = {q.ticker: q.cloture for q in brutes}
        cours |= {ticker: absent.cours for ticker, absent in sans_cours.items() if absent.cours}
        ecart = ecart_capitalisation(db, capitalisation, cours, _dt(day))

    _, indices = parse_entete(pdf)
    indices[INDICE_REPERE] = composite
    niveaux = [
        DailyBar(
            date=day, ticker=code, open=v, high=v, low=v, close=v, volume=0, haut_bas_fiable=False
        )
        for code, v in indices.items()
    ]
    series = _store(INDICES_COLLECTION)
    series.save_bars(niveaux, source=source)
    series.close()
    return {
        "seance": day.isoformat(),
        "cotations": len(quotes),
        "barres": barres,
        "obligations": len(bonds),
        "anomalies": {t: [e["motif"] for e in lignes] for t, lignes in journal.items()},
        "dividendes_a_verifier": a_verifier,
        "ecart_capitalisation": ecart,
    }


def completer_haut_bas(db: Database, cible: Date) -> int:
    """Complète le haut et le bas des séances récentes depuis le dépôt public.

    Le BOC ne publie ni haut ni bas ; la source secondaire paraît plus tard dans la soirée et
    sert donc le lendemain. Une fourchette n'est retenue que si la clôture concorde avec le
    BOC. Étape facultative : si la source ne répond pas, la collecte continue sans elle.
    Retourne le nombre de barres complétées.
    """
    barres = db[OHLCV_COLLECTION]
    filtre = {
        "haut_bas_fiable": False,
        "date": {"$gte": _dt(cible - FENETRE_HAUT_BAS), "$lte": _dt(cible)},
    }
    attendues: dict[str, list[dict[str, Any]]] = {}
    for doc in barres.find(filtre):
        attendues.setdefault(doc["ticker"], []).append(doc)
    if not attendues:
        return 0
    session = requests.Session()
    try:
        registre = discover_tickers(session)
    except (requests.RequestException, ValueError, KeyError) as exc:
        logger.warning("Source secondaire indisponible, haut/bas non complétés : %s", exc)
        return 0

    completees = 0
    operations = charger_operations(db)
    for ticker, docs in attendues.items():
        blob = fetch_github(registre[ticker], session) if ticker in registre else None
        if blob is None:
            continue
        bars = ajuster(parse_ohlcv(blob, ticker), operations.get(ticker, []))
        connues = {_dt(b.date): b for b in bars}
        for doc in docs:
            b = connues.get(doc["date"])
            if b is None or abs(b.close / doc["close"] - 1) > ECART_PRECEDENT_MAX:
                continue
            if b.low > min(doc["open"], doc["close"]) or b.high < max(doc["open"], doc["close"]):
                continue
            barres.update_one(
                {"_id": doc["_id"]},
                {"$set": {"high": b.high, "low": b.low, "haut_bas_fiable": True}, **MODIFIE},
            )
            completees += 1
    return completees


def collecter(cible: Date, forcer: bool = False) -> dict[str, Any]:
    """Collecte tous les bulletins récents encore manquants, jusqu'à ``cible`` compris.

    Avec ``forcer``, la séance ``cible`` est refaite même si elle est déjà collectée.

    Returns
    -------
    dict
        ``seances`` : bilans des séances collectées ; ``disponibles`` : toutes les séances
        récentes dont le BOC est rangé ; ``en_attente`` : jours sans bulletin, hors jours fériés
        connus ; ``refusees`` : bulletins refusés, avec le motif ; ``panne`` : motif si le site
        de la BRVM n'a pas répondu, sinon None ; ``statuts`` : titres suspendus, repris, radiés ou
        admis. Les jours non vérifiés ne sont dans aucune liste.

    Raises
    ------
    CollecteError
        Si l'historique est absent ou trop en retard.
    """
    client: MongoClient = MongoClient(MONGO_URI)
    try:
        db = client[MONGO_DB]
        verifier_historique(derniere_collecte(db, cible), cible)
        jours = jours_recents(cible)
        fermetures = charger_fermetures(db)
        faites = seances_collectees(db, jours) - ({cible} if forcer else set())

        objets = ObjectStore()
        seances: list[dict[str, Any]] = []
        en_attente: list[str] = []
        refusees: dict[str, str] = {}
        pannes: list[str] = []
        for jour in jours:
            if jour in faites:
                continue
            try:
                seances.append(collecter_seance(db, objets, jour, fetch_boc(jour)))
            except BOCUnavailableError:
                if not est_ferme(jour, fermetures):
                    en_attente.append(jour.isoformat())
            except SiteBRVMError as exc:
                logger.warning("Site de la BRVM, BOC du %s : %s", jour, exc)
                pannes.append(str(exc))
                if len(pannes) == PANNES_MAX:
                    break
            except CollecteError as exc:
                # Un bulletin fautif n'empêche pas de traiter les autres ; il sera retéléchargé.
                refusees[jour.isoformat()] = str(exc)
                oublier_boc(jour)
        return {
            "seances": seances,
            "disponibles": sorted(j.isoformat() for j in seances_collectees(db, jours)),
            "en_attente": en_attente,
            "refusees": refusees,
            "panne": pannes[-1] if pannes else None,
            "statuts": actualiser(db, _dt(jours[0])),
            "haut_bas_completes": completer_haut_bas(db, cible),
        }
    finally:
        client.close()
