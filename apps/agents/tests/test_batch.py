"""Tests de l'enchaînement du batch, avec une base et un Redis factices."""
from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from taskiq.schedule_sources import LabelScheduleSource

from brvm_agents import batch

SEANCE = "2026-07-17"


class FauxRuns:
    def __init__(self) -> None:
        self.doc: dict[str, Any] | None = None

    def find_one(self, cle: dict) -> dict | None:
        return self.doc

    def update_one(self, cle: dict, maj: dict, upsert: bool) -> None:
        self.doc = {**(self.doc or cle), **maj["$set"]}


class FauxRedis:
    def __init__(self) -> None:
        self.publies: list[tuple[str, dict]] = []

    async def publish(self, canal: str, message: str) -> None:
        self.publies.append((canal, json.loads(message)))


class Banc:
    """Exécute la chaîne avec des étapes simulées et note l'ordre des appels."""

    def __init__(self) -> None:
        self.runs, self.redis = FauxRuns(), FauxRedis()
        self.appels: list[str] = []
        self.reponses: dict[str, Any] = {"batch.collecte": {"seances": []}}

    async def _lancer(self, etape: batch.Etape, seance: str, delai: float) -> Any:
        self.appels.append(etape.task_name)
        reponse = self.reponses.get(etape.task_name, 1)
        if isinstance(reponse, Exception):
            raise reponse
        return reponse

    def jouer(self, forcer: bool = False, derniere: bool = False) -> str:
        self.appels.clear()
        bilan = asyncio.run(
            batch._enchainer(
                {"batch_runs": self.runs},  # type: ignore[arg-type]
                self.redis,  # type: ignore[arg-type]
                SEANCE, forcer, derniere, self._lancer,
            )
        )
        return bilan["statut"]


@pytest.fixture
def banc() -> Banc:
    return Banc()


def test_ordre_puis_publication_unique(banc: Banc) -> None:
    assert banc.jouer() == "publie"
    assert banc.appels == [
        "batch.collecte", "batch.indicateurs", "batch.fiabilite", "batch.safety_score",
    ]
    assert banc.redis.publies == [(batch.CANAL_DONNEES_PRETES, {"seance": SEANCE})]

    assert banc.jouer() == "deja_publie"
    assert banc.appels == [] and len(banc.redis.publies) == 1
    assert banc.jouer(forcer=True) == "publie"


def test_echec_bloque_la_publication_et_alerte_une_fois(banc: Banc) -> None:
    banc.reponses["batch.indicateurs"] = RuntimeError("panne")
    assert banc.jouer() == "echec"
    assert "batch.safety_score" not in banc.appels
    assert banc.jouer() == "echec"
    assert [canal for canal, _ in banc.redis.publies] == [batch.CANAL_ALERTES]
    assert "panne" in banc.redis.publies[0][1]["message"]

    banc.reponses["batch.indicateurs"] = 1  # la tentative suivante reprend et publie
    assert banc.jouer() == "publie"
    assert banc.runs.doc is not None and banc.runs.doc["erreur"] is None


def test_boc_absent_alerte_seulement_en_fin_de_soiree(banc: Banc) -> None:
    banc.reponses["batch.collecte"] = None
    assert banc.jouer() == "boc_absent"
    assert banc.redis.publies == []
    assert banc.jouer(derniere=True) == "boc_absent"
    assert [canal for canal, _ in banc.redis.publies] == [batch.CANAL_ALERTES]


def test_planification() -> None:
    async def lire() -> list:
        source = LabelScheduleSource(batch.broker)
        await source.startup()
        return await source.get_schedules()

    planifiees = {(t.task_name, t.cron): t.kwargs for t in asyncio.run(lire())}
    assert planifiees == {
        ("batch.du_soir", "0,30 17-20 * * 1-5"): {},
        ("batch.du_soir", "0 21 * * 1-5"): {"derniere_tentative": True},
    }
