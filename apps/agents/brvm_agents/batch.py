"""Batch du soir, sans LLM, orchestré par taskiq (CDC §4.3.1 et §5.7).

Une tâche parente appelle les étapes dans l'ordre : collecte, puis, pour chaque séance à publier,
indicateurs, fiabilité et Safety Score. Le Prédicteur et le Sentiment s'ajouteront à ``ETAPES``.
Une séance complète est marquée « publie » dans ``batch_runs`` et annoncée sur Redis. Au premier
échec, la chaîne s'arrête, la séance n'est pas publiée et une alerte interne est émise.

La BRVM publie souvent le BOC en retard, à toute heure. Le planificateur passe donc cinq fois par
jour (heure d'Abidjan, UTC), week-end compris, et reprend tous les bulletins récents encore
manquants. Quand un bulletin arrive après ceux des séances suivantes, celles-ci sont recalculées.

Usage :
    taskiq worker brvm_agents.batch:broker --workers 1
    taskiq scheduler brvm_agents.batch:scheduler
    python -m brvm_agents.batch [--date AAAA-MM-JJ] [--forcer]     (sans worker)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import uuid
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from typing import Any

from brvm_scraper.collecte import collecter
from pymongo import MongoClient
from pymongo.collection import Collection
from pymongo.database import Database
from redis.asyncio import Redis
from taskiq import AsyncTaskiqDecoratedTask, TaskiqScheduler
from taskiq.schedule_sources import LabelScheduleSource
from taskiq_redis import ListQueueBroker, RedisAsyncResultBackend

from . import fiabilite, indicateurs, safety
from .config import MONGO_DB, MONGO_URI, REDIS_URL

logger = logging.getLogger(__name__)

CANAL_DONNEES_PRETES = "brvm:donnees_pretes"
CANAL_ALERTES = "brvm:alertes_internes"
CLE_VERROU = "brvm:batch_du_soir:verrou"
DUREE_VERROU = 2 * 3600  # secondes ; ne sert que si le worker meurt sans libérer le verrou
DELAI_COLLECTE = 25 * 60  # rattrapage compris, avec 10 s d'attente entre deux requêtes BRVM
DELAI_CALCUL = 6 * 60
RETARD_ALERTE = 5  # jours sans bulletin avant d'alerter (retard anormal ou jour férié)

# Le worker attend ses messages par une lecture bloquante : sans socket_timeout=None, le délai
# de 5 s posé par défaut par redis-py 8 fait tomber un worker inactif.
broker = ListQueueBroker(
    REDIS_URL, queue_name="brvm:batch", socket_timeout=None
).with_result_backend(
    RedisAsyncResultBackend(REDIS_URL, result_ex_time=24 * 3600)
)
scheduler = TaskiqScheduler(broker, sources=[LabelScheduleSource(broker)])

Etape = AsyncTaskiqDecoratedTask[..., Any]
Lanceur = Callable[..., Awaitable[Any]]  # (étape, délai, *arguments)


@contextmanager
def _base() -> Iterator[Database]:
    client: MongoClient = MongoClient(MONGO_URI)
    try:
        yield client[MONGO_DB]
    finally:
        client.close()


# Fonctions synchrones : taskiq les exécute dans un fil séparé, sans bloquer le worker.
@broker.task(task_name="batch.collecte")
def etape_collecte(cible: str, forcer: bool = False) -> dict[str, Any]:
    """Bulletins récents manquants : validation et séries."""
    return collecter(date.fromisoformat(cible), forcer)


@broker.task(task_name="batch.indicateurs")
def etape_indicateurs(seance: str) -> int:
    """Indicateurs techniques dans ``indicators``."""
    with _base() as db:
        return indicateurs.calculer_et_stocker(db, datetime.fromisoformat(seance))


@broker.task(task_name="batch.fiabilite")
def etape_fiabilite(seance: str) -> dict[str, Any]:
    """Score de fiabilité des données dans ``data_quality``."""
    with _base() as db:
        return fiabilite.evaluer_et_stocker(db, datetime.fromisoformat(seance))


@broker.task(task_name="batch.safety_score")
def etape_safety_score(seance: str) -> int:
    """Safety Score dans ``risk_scores``. Dernière étape : c'est elle que lit l'API."""
    with _base() as db:
        return len(safety.noter_et_stocker(db, datetime.fromisoformat(seance)))


# Étapes de calcul, dans l'ordre, après la collecte.
ETAPES: list[tuple[str, Etape]] = [
    ("indicateurs", etape_indicateurs),
    ("fiabilite", etape_fiabilite),
    ("safety_score", etape_safety_score),
]


async def lancer_par_broker(etape: Etape, delai: float, *args: Any) -> Any:
    """Confie l'étape à un worker et attend son résultat."""
    envoi = await etape.kiq(*args)
    resultat = await envoi.wait_result(timeout=delai)
    resultat.raise_for_error()
    return resultat.return_value


async def lancer_sur_place(etape: Etape, delai: float, *args: Any) -> Any:
    """Exécute l'étape dans ce processus, sans worker (lancement manuel)."""
    return await asyncio.to_thread(etape.original_func, *args)


async def _alerter(redis: Redis, seance: str, message: str) -> None:
    logger.error("Batch du soir, séance du %s : %s", seance, message)
    await redis.publish(
        CANAL_ALERTES,
        json.dumps({"source": "batch_du_soir", "seance": seance, "message": message}),
    )


async def _noter(runs: Collection, seance: str, **champs: Any) -> None:
    champs["maj"] = datetime.now(UTC)
    await asyncio.to_thread(runs.update_one, {"_id": seance}, {"$set": champs}, True)


async def _signaler_echec(runs: Collection, redis: Redis, seance: str, erreur: str) -> None:
    """Note l'échec d'une séance et alerte, une seule fois par erreur."""
    precedent = await asyncio.to_thread(runs.find_one, {"_id": seance}) or {}
    await _noter(runs, seance, statut="echec", erreur=erreur)
    if precedent.get("erreur") != erreur:
        await _alerter(redis, seance, erreur)


async def _suivre_retards(
    runs: Collection, redis: Redis, en_attente: list[str], cible: str
) -> None:
    """Note les jours sans bulletin et alerte, une fois, quand l'attente devient anormale."""
    for jour in en_attente:
        precedent = await asyncio.to_thread(runs.find_one, {"_id": jour}) or {}
        tardif = (date.fromisoformat(cible) - date.fromisoformat(jour)).days >= RETARD_ALERTE
        if tardif and not precedent.get("retard_signale"):
            await _alerter(redis, jour, "BOC toujours introuvable (jour férié ou retard anormal)")
        await _noter(runs, jour, statut="boc_absent", erreur=None, retard_signale=tardif)


async def _enchainer(
    runs: Collection, redis: Redis, cible: str, forcer: bool, lancer: Lanceur
) -> dict[str, Any]:
    bilan: dict[str, Any] = {"cible": cible, "publiees": []}
    seance, etape = cible, "collecte"
    try:
        collecte = await lancer(etape_collecte, DELAI_COLLECTE, cible, forcer)
        bilan["collecte"] = collecte
        await _suivre_retards(runs, redis, collecte["en_attente"], cible)
        for jour, motif in collecte["refusees"].items():
            await _signaler_echec(runs, redis, jour, motif)

        # À publier : les séances nouvelles ou inachevées, et toutes celles qui les suivent,
        # dont les calculs changent quand un bulletin arrive après coup.
        disponibles = collecte["disponibles"]
        filtre = {"_id": {"$in": disponibles}, "statut": "publie"}
        publiees = await asyncio.to_thread(lambda: {d["_id"] for d in runs.find(filtre)})
        nouvelles = {s["seance"] for s in collecte["seances"]}
        a_faire = [j for j in disponibles if j in nouvelles or j not in publiees]
        a_publier = [j for j in disponibles if a_faire and j >= a_faire[0]]
        for seance in a_publier:
            resultats = {}
            for etape, tache in ETAPES:
                resultats[etape] = await lancer(tache, DELAI_CALCUL, seance)
            await _noter(runs, seance, statut="publie", erreur=None, etapes=resultats)
            await redis.publish(CANAL_DONNEES_PRETES, json.dumps({"seance": seance}))
            bilan["publiees"].append(seance)
        if bilan["publiees"]:
            bilan["statut"] = "publie"
        else:
            bilan["statut"] = "echec" if collecte["refusees"] else "rien_de_neuf"
    except Exception as exc:  # toute erreur doit bloquer la publication et alerter
        logger.exception("Étape %s en échec", etape)
        bilan["statut"] = "echec"
        bilan["erreur"] = f"étape {etape} : {exc or type(exc).__name__}"
        await _signaler_echec(runs, redis, seance, bilan["erreur"])
    return bilan


async def executer(
    cible: date, forcer: bool = False, lancer: Lanceur = lancer_par_broker
) -> dict[str, Any]:
    """Publie toutes les séances prêtes jusqu'à ``cible``, sous un verrou anti-doublon.

    Returns
    -------
    dict
        Cible, statut (publie, rien_de_neuf, echec, verrouille), séances publiées et bilan de
        la collecte.
    """
    jeton = uuid.uuid4().hex
    async with Redis.from_url(REDIS_URL, decode_responses=True) as redis:
        if not await redis.set(CLE_VERROU, jeton, nx=True, ex=DUREE_VERROU):
            return {"cible": cible.isoformat(), "statut": "verrouille", "publiees": []}
        try:
            with _base() as db:
                return await _enchainer(
                    db["batch_runs"], redis, cible.isoformat(), forcer, lancer
                )
        finally:
            if await redis.get(CLE_VERROU) == jeton:
                await redis.delete(CLE_VERROU)


@broker.task(task_name="batch.du_soir", schedule=[{"cron": "0 7,13,17,19,21 * * *"}])
async def batch_du_soir() -> dict[str, Any]:
    """Tâche parente planifiée : traite toutes les séances prêtes jusqu'à aujourd'hui."""
    bilan = await executer(datetime.now(UTC).date())
    logger.info("Batch du soir : %s, séances publiées %s", bilan["statut"], bilan["publiees"])
    return {"statut": bilan["statut"], "publiees": bilan["publiees"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="brvm-batch", description="Lance le batch du soir tout de suite, sans worker."
    )
    parser.add_argument(
        "--date", type=date.fromisoformat, default=datetime.now(UTC).date(),
        help="Dernière séance à traiter, AAAA-MM-JJ (défaut : aujourd'hui)",
    )
    parser.add_argument(
        "--forcer", action="store_true", help="Refaire la séance --date, même déjà publiée"
    )
    args = parser.parse_args(argv)
    bilan = asyncio.run(executer(args.date, forcer=args.forcer, lancer=lancer_sur_place))
    print(json.dumps(bilan, default=str, ensure_ascii=False, indent=2))
    return 0 if bilan["statut"] in ("publie", "rien_de_neuf") else 1


if __name__ == "__main__":
    raise SystemExit(main())
