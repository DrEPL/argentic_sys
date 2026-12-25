"""Batch du soir, sans LLM, orchestré par taskiq (CDC §4.3.1 et §5.7).

Une tâche parente appelle les étapes dans l'ordre : collecte, indicateurs, fiabilité, Safety
Score. Le Prédicteur et le Sentiment s'ajouteront à ``ETAPES``. Si tout réussit, le batch est
marqué « publie » dans ``batch_runs`` et l'événement « données prêtes » part sur Redis. Au
premier échec, la chaîne s'arrête, rien n'est publié et une alerte interne est émise.

Le planificateur tente sa chance toutes les 30 minutes de 17 h à 21 h (heure d'Abidjan, UTC),
du lundi au vendredi : une tentative ne fait rien si la séance est déjà publiée, et la suivante
reprend après un échec.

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
DUREE_VERROU = 45 * 60  # secondes ; supérieure à la somme des délais ci-dessous
DELAI_COLLECTE = 25 * 60  # rattrapage compris, avec 10 s d'attente entre deux requêtes BRVM
DELAI_CALCUL = 6 * 60

# Le worker attend ses messages par une lecture bloquante : sans socket_timeout=None, le délai
# de 5 s posé par défaut par redis-py 8 fait tomber un worker inactif.
broker = ListQueueBroker(
    REDIS_URL, queue_name="brvm:batch", socket_timeout=None
).with_result_backend(
    RedisAsyncResultBackend(REDIS_URL, result_ex_time=24 * 3600)
)
scheduler = TaskiqScheduler(broker, sources=[LabelScheduleSource(broker)])

Etape = AsyncTaskiqDecoratedTask[[str], Any]
Lanceur = Callable[[Etape, str, float], Awaitable[Any]]


@contextmanager
def _base() -> Iterator[Database]:
    client: MongoClient = MongoClient(MONGO_URI)
    try:
        yield client[MONGO_DB]
    finally:
        client.close()


# Fonctions synchrones : taskiq les exécute dans un fil séparé, sans bloquer le worker.
@broker.task(task_name="batch.collecte")
def etape_collecte(seance: str) -> dict[str, Any] | None:
    """BOC, validation et séries. None si le bulletin n'est pas encore paru."""
    return collecter(date.fromisoformat(seance))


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


async def lancer_par_broker(etape: Etape, seance: str, delai: float) -> Any:
    """Confie l'étape à un worker et attend son résultat."""
    envoi = await etape.kiq(seance)
    resultat = await envoi.wait_result(timeout=delai)
    resultat.raise_for_error()
    return resultat.return_value


async def lancer_sur_place(etape: Etape, seance: str, delai: float) -> Any:
    """Exécute l'étape dans ce processus, sans worker (lancement manuel)."""
    return await asyncio.to_thread(etape.original_func, seance)


async def _alerter(redis: Redis, seance: str, message: str) -> None:
    logger.error("Batch du soir, séance du %s : %s", seance, message)
    await redis.publish(
        CANAL_ALERTES,
        json.dumps({"source": "batch_du_soir", "seance": seance, "message": message}),
    )


async def _enchainer(
    db: Database, redis: Redis, seance: str, forcer: bool, derniere_tentative: bool,
    lancer: Lanceur,
) -> dict[str, Any]:
    cle = {"_id": seance}
    precedent = await asyncio.to_thread(db["batch_runs"].find_one, cle) or {}
    if precedent.get("statut") == "publie" and not forcer:
        return {"seance": seance, "statut": "deja_publie"}

    suivi: dict[str, Any] = {"debut": datetime.now(UTC), "erreur": None, "etapes": {}}
    etape_en_cours = "collecte"
    try:
        collecte = await lancer(etape_collecte, seance, DELAI_COLLECTE)
        suivi["etapes"]["collecte"] = collecte
        if collecte is None:
            suivi["statut"] = "boc_absent"
        else:
            for etape_en_cours, tache in ETAPES:
                suivi["etapes"][etape_en_cours] = await lancer(tache, seance, DELAI_CALCUL)
            suivi["statut"] = "publie"
    except Exception as exc:  # toute erreur doit bloquer la publication et alerter
        logger.exception("Étape %s en échec", etape_en_cours)
        suivi["statut"] = "echec"
        suivi["erreur"] = f"étape {etape_en_cours} : {exc or type(exc).__name__}"

    suivi["fin"] = datetime.now(UTC)
    await asyncio.to_thread(db["batch_runs"].update_one, cle, {"$set": suivi}, True)

    if suivi["statut"] == "publie":
        await redis.publish(CANAL_DONNEES_PRETES, json.dumps({"seance": seance}))
    elif suivi["statut"] == "boc_absent" and derniere_tentative:
        await _alerter(redis, seance, "BOC introuvable en fin de soirée (jour férié ou retard)")
    elif suivi["erreur"] and suivi["erreur"] != precedent.get("erreur"):
        await _alerter(redis, seance, suivi["erreur"])  # une seule alerte par erreur
    return {"seance": seance, **suivi}


async def executer(
    seance: date,
    forcer: bool = False,
    derniere_tentative: bool = False,
    lancer: Lanceur = lancer_par_broker,
) -> dict[str, Any]:
    """Exécute la chaîne pour une séance, sous un verrou qui interdit deux batchs simultanés.

    Returns
    -------
    dict
        Séance, statut (publie, deja_publie, boc_absent, echec, verrouille) et détail des étapes.
    """
    jeton = uuid.uuid4().hex
    async with Redis.from_url(REDIS_URL, decode_responses=True) as redis:
        if not await redis.set(CLE_VERROU, jeton, nx=True, ex=DUREE_VERROU):
            return {"seance": seance.isoformat(), "statut": "verrouille"}
        try:
            with _base() as db:
                return await _enchainer(
                    db, redis, seance.isoformat(), forcer, derniere_tentative, lancer
                )
        finally:
            if await redis.get(CLE_VERROU) == jeton:
                await redis.delete(CLE_VERROU)


@broker.task(
    task_name="batch.du_soir",
    schedule=[
        {"cron": "0,30 17-20 * * 1-5"},
        {"cron": "0 21 * * 1-5", "kwargs": {"derniere_tentative": True}},
    ],
)
async def batch_du_soir(derniere_tentative: bool = False) -> dict[str, Any]:
    """Tâche parente planifiée : traite la séance du jour."""
    bilan = await executer(datetime.now(UTC).date(), derniere_tentative=derniere_tentative)
    logger.info("Batch du soir, séance du %s : %s", bilan["seance"], bilan["statut"])
    return {"seance": bilan["seance"], "statut": bilan["statut"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="brvm-batch", description="Lance le batch du soir tout de suite, sans worker."
    )
    parser.add_argument(
        "--date", type=date.fromisoformat, default=datetime.now(UTC).date(),
        help="Séance AAAA-MM-JJ (défaut : aujourd'hui)",
    )
    parser.add_argument("--forcer", action="store_true", help="Refaire une séance déjà publiée")
    args = parser.parse_args(argv)
    bilan = asyncio.run(executer(args.date, forcer=args.forcer, lancer=lancer_sur_place))
    print(json.dumps(bilan, default=str, ensure_ascii=False, indent=2))
    return 0 if bilan["statut"] in ("publie", "deja_publie") else 1


if __name__ == "__main__":
    raise SystemExit(main())
