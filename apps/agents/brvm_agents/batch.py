"""Batch du soir, sans LLM, orchestré par taskiq (CDC §4.3.1 et §5.7).

Une tâche parente appelle les étapes dans l'ordre : collecte, puis, pour chaque séance à publier,
indicateurs, fiabilité, prévision de volatilité avec ses fourchettes de prix, note de risque des
obligations, Safety Score et note des comptes. Le Sentiment s'ajoutera à ``ETAPES``. Les avis
officiels, les dividendes, les notations, les fondamentaux et le cours du dollar sont mis à jour en
dernier, une fois les scores publiés. Le passage se termine par le contrôle de l'état des données.
Une séance complète est marquée « publie » dans ``batch_runs`` et annoncée sur Redis. Au premier
échec, la chaîne s'arrête, la séance n'est pas publiée et l'équipe est alertée par email.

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
from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from typing import Any

from brvm_scraper import avis, fondamentaux, notations, taux_change
from brvm_scraper.collecte import collecter
from brvm_scraper.storage import ObjectStore
from pymongo import MongoClient
from pymongo.collection import Collection
from pymongo.database import Database
from redis.asyncio import Redis
from taskiq import AsyncTaskiqDecoratedTask, TaskiqScheduler
from taskiq.schedule_sources import LabelScheduleSource
from taskiq_redis import ListQueueBroker, RedisAsyncResultBackend

from . import alertes, etat, fiabilite, indicateurs, obligations, safety, volatilite
from .config import MONGO_DB, MONGO_URI, REDIS_URL

logger = logging.getLogger(__name__)

CANAL_DONNEES_PRETES = "brvm:donnees_pretes"
CLE_VERROU = "brvm:batch_du_soir:verrou"
DUREE_VERROU = 2 * 3600  # secondes ; ne sert que si le worker meurt sans libérer le verrou
DELAI_COLLECTE = 25 * 60  # rattrapage compris, avec 10 s d'attente entre deux requêtes BRVM
DELAI_CALCUL = 6 * 60
RETARD_ALERTE = 5  # jours sans bulletin avant d'alerter (retard anormal ou fermeture non annoncée)
CLE_PANNE = "panne_brvm:"
CLE_RETARD = "retard:"
MESSAGE_FRAGILE = f"données devenues peu fiables (score sous {fiabilite.SEUIL_FRAGILE})"
MESSAGES_SERIE = {
    "rupture_de_serie": "fractionnement probable, série de cours non prolongée",
    "saut_inexplique": "saut de cours sans avis connu, opération sur titre à vérifier",
}
MESSAGES_STATUT = {
    "suspendu": "cotation suspendue",
    "cote": "reprise de la cotation, ou nouvelle admission",
    "radie": "absent des derniers bulletins, radiation probable",
}

# Le worker attend ses messages par une lecture bloquante : sans socket_timeout=None, le délai
# de 5 s posé par défaut par redis-py 8 fait tomber un worker inactif.
broker = ListQueueBroker(
    REDIS_URL, queue_name="brvm:batch", socket_timeout=None
).with_result_backend(RedisAsyncResultBackend(REDIS_URL, result_ex_time=24 * 3600))
scheduler = TaskiqScheduler(broker, sources=[LabelScheduleSource(broker)])

Etape = AsyncTaskiqDecoratedTask[..., Any]
Lanceur = Callable[..., Awaitable[Any]]  # (étape, délai, *arguments)


@contextmanager
def _base() -> Generator[Database]:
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


@broker.task(task_name="batch.volatilite")
def etape_volatilite(seance: str) -> int:
    """Volatilité attendue et fourchettes de prix à 5, 20 et 60 séances dans ``predictions``."""
    with _base() as db:
        return len(volatilite.prevoir_et_stocker(db, datetime.fromisoformat(seance)))


@broker.task(task_name="batch.obligations")
def etape_obligations(seance: str) -> int:
    """Note de risque des obligations dans ``bond_scores``."""
    with _base() as db:
        return len(obligations.noter_et_stocker(db, datetime.fromisoformat(seance)))


@broker.task(task_name="batch.safety_score")
def etape_safety_score(seance: str) -> int:
    """Safety Score et note des comptes dans ``risk_scores``. Dernière étape : l'API les lit."""
    with _base() as db:
        return len(safety.noter_et_stocker(db, datetime.fromisoformat(seance)))


@broker.task(task_name="batch.avis")
def etape_avis() -> dict[str, Any]:
    """Avis officiels et dividendes, sans archiver les PDF."""
    with _base() as db:
        return avis.mettre_a_jour(db, ObjectStore())


@broker.task(task_name="batch.notations")
def etape_notations() -> list[str]:
    """Notations des émetteurs. Retourne les avis à lire à la main."""
    with _base() as db:
        return notations.actualiser(db)


@broker.task(task_name="batch.fondamentaux")
def etape_fondamentaux() -> dict[str, Any]:
    """Comptes annuels, PER, nombre de titres et flottant, pour la séance suivante."""
    with _base() as db:
        return fondamentaux.mettre_a_jour(db, ObjectStore())


@broker.task(task_name="batch.taux_change")
def etape_taux_change() -> int:
    """Cours du dollar en FCFA."""
    with _base() as db:
        return taux_change.mettre_a_jour(db)


@broker.task(task_name="batch.etat")
def etape_etat(cible: str, reussies: list[str]) -> list[str]:
    """Date et couverture de chaque jeu dans ``data_status``. Retourne les alertes à envoyer."""
    with _base() as db:
        return etat.controler(db, datetime.fromisoformat(cible), reussies)


# Étapes de calcul, dans l'ordre, après la collecte.
ETAPES: list[tuple[str, Etape]] = [
    ("indicateurs", etape_indicateurs),
    ("fiabilite", etape_fiabilite),
    ("volatilite", etape_volatilite),
    ("obligations", etape_obligations),
    ("safety_score", etape_safety_score),
]
# Données de référence, mises à jour après les scores : leur échec ne bloque rien.
REFERENCES: list[tuple[str, Etape]] = [
    ("avis et dividendes", etape_avis),
    ("notations", etape_notations),  # après les avis, qui signalent les nouvelles notes
    ("fondamentaux", etape_fondamentaux),
    ("cours du dollar", etape_taux_change),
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


async def _noter(runs: Collection, seance: str, **champs: Any) -> None:
    champs["maj"] = datetime.now(UTC)
    await asyncio.to_thread(runs.update_one, {"_id": seance}, {"$set": champs}, True)


async def _signaler_echec(runs: Collection, boite: Collection, seance: str, erreur: str) -> None:
    """Note l'échec d'une séance et alerte, une seule fois par erreur."""
    precedent = await asyncio.to_thread(runs.find_one, {"_id": seance}) or {}
    if precedent.get("erreur") != erreur:
        await asyncio.to_thread(alertes.deposer, boite, seance, erreur)
    await _noter(runs, seance, statut="echec", erreur=erreur)


async def _signaler_panne(boite: Collection, cible: str, motif: str | None) -> None:
    """Alerte le jour même, une fois par jour, quand le site de la BRVM ne répond pas."""
    if motif is None:
        # Si l'alerte n'a pas pu partir, c'est souvent la connexion de cette machine qui manquait.
        await asyncio.to_thread(alertes.retirer, boite, CLE_PANNE)
        return
    message = f"site de la BRVM en panne ({motif}), nouveaux bulletins impossibles à vérifier"
    await asyncio.to_thread(alertes.deposer, boite, cible, message, CLE_PANNE + cible)


async def _signaler_titres(
    boite: Collection, seance: str, tickers: list[str], message: str
) -> None:
    """Alerte sur les données d'un titre, au plus une fois par mois pour un même problème."""
    for ticker in tickers:
        texte = f"{ticker} : {message}"
        cle = f"titre:{seance[:7]}:{texte}"
        await asyncio.to_thread(alertes.deposer, boite, seance, texte, cle)


async def _suivre_retards(
    runs: Collection, boite: Collection, collecte: dict[str, Any], cible: str
) -> None:
    """Note les jours sans bulletin et alerte, une fois, quand l'attente devient anormale.

    L'alerte est retirée si le bulletin arrive avant qu'elle soit envoyée.
    """
    for jour in (*collecte["disponibles"], *collecte["refusees"]):
        await asyncio.to_thread(alertes.retirer, boite, CLE_RETARD + jour)
    for jour in collecte["en_attente"]:
        if (date.fromisoformat(cible) - date.fromisoformat(jour)).days >= RETARD_ALERTE:
            message = "bulletin toujours introuvable (retard anormal ou fermeture non annoncée)"
            await asyncio.to_thread(alertes.deposer, boite, jour, message, CLE_RETARD + jour)
        await _noter(runs, jour, statut="boc_absent", erreur=None)


async def _enchainer(
    runs: Collection, boite: Collection, redis: Redis, cible: str, forcer: bool, lancer: Lanceur
) -> dict[str, Any]:
    bilan: dict[str, Any] = {"cible": cible, "publiees": []}
    seance, etape = cible, "collecte"
    try:
        collecte = await lancer(etape_collecte, DELAI_COLLECTE, cible, forcer)
        bilan["collecte"] = collecte
        await _signaler_panne(boite, cible, collecte["panne"])
        await _suivre_retards(runs, boite, collecte, cible)
        for jour, motif in collecte["refusees"].items():
            await _signaler_echec(runs, boite, jour, motif)
        for s in collecte["seances"]:
            for motif, message in MESSAGES_SERIE.items():
                touches = [t for t, motifs in s["anomalies"].items() if motif in motifs]
                await _signaler_titres(boite, s["seance"], touches, message)
            for annonce in s["dividendes_a_verifier"]:
                message = f"dividende à vérifier dans le bulletin : {annonce}"
                await asyncio.to_thread(
                    alertes.deposer, boite, s["seance"], message, f"dividende:{annonce}"
                )
            if ecart := s["ecart_capitalisation"]:
                # Une alerte par mois et par motif, donné par le premier mot du message.
                cle = f"capitalisation:{s['seance'][:7]}:{ecart.split()[0]}"
                await asyncio.to_thread(alertes.deposer, boite, s["seance"], ecart, cle)
        for c in collecte["statuts"]:
            await _signaler_titres(boite, c["depuis"], [c["ticker"]], MESSAGES_STATUT[c["statut"]])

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
            devenus = resultats["fiabilite"]["devenus_fragiles"]
            await _signaler_titres(boite, seance, devenus, MESSAGE_FRAGILE)
            bilan["publiees"].append(seance)
        if bilan["publiees"]:
            bilan["statut"] = "publie"
        elif collecte["refusees"]:
            bilan["statut"] = "echec"
        else:
            bilan["statut"] = "panne_source" if collecte["panne"] else "rien_de_neuf"
    except Exception as exc:  # toute erreur doit bloquer la publication et alerter
        logger.exception("Étape %s en échec", etape)
        bilan["statut"] = "echec"
        bilan["erreur"] = f"étape {etape} : {exc or type(exc).__name__}"
        await _signaler_echec(runs, boite, seance, bilan["erreur"])
    return bilan


async def _tenter(
    boite: Collection, cible: str, lancer: Lanceur, sujet: str, etape: Etape, *args: Any
) -> Any:
    """Lance une étape annexe. Un échec alerte une fois par jour, sans rien bloquer."""
    try:
        return await lancer(etape, DELAI_CALCUL, *args)
    except Exception as exc:
        logger.exception("Échec de la mise à jour : %s", sujet)
        message = f"{sujet} : mise à jour impossible, {exc or type(exc).__name__}"
        await asyncio.to_thread(alertes.deposer, boite, cible, message, f"{sujet}:{cible}")
        return None


async def _suivre_references(boite: Collection, cible: str, lancer: Lanceur) -> dict[str, Any]:
    """Met à jour les données de référence, puis contrôle l'état de toutes les données."""
    bilans = {
        sujet: await _tenter(boite, cible, lancer, sujet, etape) for sujet, etape in REFERENCES
    }
    for document in bilans["notations"] or []:
        message = f"avis de notation à ajouter à notations.csv : {document}"
        await asyncio.to_thread(alertes.deposer, boite, cible, message, f"notation:{document}")
    reussies = [sujet for sujet, bilan in bilans.items() if bilan is not None]
    for message in (
        await _tenter(boite, cible, lancer, "état des données", etape_etat, cible, reussies) or []
    ):
        await asyncio.to_thread(alertes.deposer, boite, cible, message)
    return bilans


async def executer(
    cible: date, forcer: bool = False, lancer: Lanceur = lancer_par_broker
) -> dict[str, Any]:
    """Publie toutes les séances prêtes jusqu'à ``cible``, sous un verrou anti-doublon.

    Returns
    -------
    dict
        Cible, statut (publie, rien_de_neuf, panne_source, echec, verrouille), séances publiées,
        bilans de la collecte et des données de référence (None pour une mise à jour en échec).
    """
    jeton = uuid.uuid4().hex
    async with Redis.from_url(REDIS_URL, decode_responses=True) as redis:
        if not await redis.set(CLE_VERROU, jeton, nx=True, ex=DUREE_VERROU):
            return {"cible": cible.isoformat(), "statut": "verrouille", "publiees": []}
        try:
            with _base() as db:
                boite = db[alertes.COLLECTION]
                bilan = await _enchainer(
                    db["batch_runs"], boite, redis, cible.isoformat(), forcer, lancer
                )
                bilan["references"] = await _suivre_references(boite, cible.isoformat(), lancer)
                await asyncio.to_thread(alertes.envoyer_en_attente, boite)
                return bilan
        finally:
            if await redis.get(CLE_VERROU) == jeton:
                await redis.delete(CLE_VERROU)


@broker.task(task_name="batch.du_soir", schedule=[{"cron": "0 7,13,17,19,21 * * *"}])
async def batch_du_soir() -> dict[str, Any]:
    """Tâche parente planifiée : traite toutes les séances prêtes jusqu'à aujourd'hui."""
    try:
        bilan = await executer(datetime.now(UTC).date())
    except Exception as exc:  # MongoDB ou Redis injoignable : l'alerte n'a pas pu être rangée
        corps = f"Le batch du soir n'a pas pu tourner : {exc or type(exc).__name__}"
        await asyncio.to_thread(alertes.envoyer_email, "batch du soir arrêté", corps)
        raise
    logger.info("Batch du soir : %s, séances publiées %s", bilan["statut"], bilan["publiees"])
    return {"statut": bilan["statut"], "publiees": bilan["publiees"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="brvm-batch", description="Lance le batch du soir tout de suite, sans worker."
    )
    parser.add_argument(
        "--date",
        type=date.fromisoformat,
        default=datetime.now(UTC).date(),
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
