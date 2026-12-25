"""Tests de l'enchaînement du batch, avec une base et un Redis factices."""
from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from taskiq.schedule_sources import LabelScheduleSource

from brvm_agents import batch

CALCULS = ["batch.indicateurs", "batch.fiabilite", "batch.safety_score"]


class FauxRuns:
    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}

    def find_one(self, cle: dict) -> dict | None:
        return self.docs.get(cle["_id"])

    def find(self, filtre: dict) -> list[dict]:
        return [
            d for i, d in self.docs.items()
            if i in filtre["_id"]["$in"] and d["statut"] == filtre["statut"]
        ]

    def update_one(self, cle: dict, maj: dict, upsert: bool) -> None:
        self.docs[cle["_id"]] = {**self.docs.get(cle["_id"], cle), **maj["$set"]}


class FauxRedis:
    def __init__(self) -> None:
        self.publies: list[tuple[str, dict]] = []

    async def publish(self, canal: str, message: str) -> None:
        self.publies.append((canal, json.loads(message)))


class Banc:
    """Exécute la chaîne avec des étapes simulées et note l'ordre des appels."""

    def __init__(self) -> None:
        self.runs, self.redis = FauxRuns(), FauxRedis()
        self.appels: list[tuple[str, str]] = []
        self.disponibles: list[str] = []
        self.panne: Exception | None = None

    def jouer(
        self, nouvelles: list[str], en_attente: tuple[str, ...] = (),
        refusees: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        self.appels.clear()
        self.disponibles = sorted({*self.disponibles, *nouvelles})

        async def lancer(etape: batch.Etape, delai: float, *args: Any) -> Any:
            if etape.task_name == "batch.collecte":
                return {
                    "seances": [{"seance": j} for j in nouvelles],
                    "disponibles": self.disponibles,
                    "en_attente": list(en_attente),
                    "refusees": refusees or {},
                }
            self.appels.append((etape.task_name, args[0]))
            if self.panne and etape.task_name == "batch.fiabilite":
                raise self.panne
            return 1

        return asyncio.run(
            batch._enchainer(
                self.runs,  # type: ignore[arg-type]
                self.redis,  # type: ignore[arg-type]
                "2026-07-17", False, lancer,
            )
        )

    def alertes(self) -> list[str]:
        return [m["seance"] for canal, m in self.redis.publies if canal == batch.CANAL_ALERTES]


@pytest.fixture
def banc() -> Banc:
    return Banc()


def test_ordre_puis_publication_unique(banc: Banc) -> None:
    assert banc.jouer(["2026-07-17"])["statut"] == "publie"
    assert banc.appels == [(e, "2026-07-17") for e in CALCULS]
    assert banc.redis.publies == [(batch.CANAL_DONNEES_PRETES, {"seance": "2026-07-17"})]

    assert banc.jouer([])["statut"] == "rien_de_neuf"
    assert banc.appels == [] and len(banc.redis.publies) == 1


def test_bulletin_arrive_apres_les_suivants(banc: Banc) -> None:
    banc.jouer(["2026-07-15", "2026-07-17"], en_attente=("2026-07-16",))
    assert banc.runs.docs["2026-07-16"]["statut"] == "boc_absent"
    # Le 16 arrive : il est publié et le 17 recalculé, mais pas le 15.
    assert banc.jouer(["2026-07-16"])["publiees"] == ["2026-07-16", "2026-07-17"]
    assert banc.runs.docs["2026-07-16"]["statut"] == "publie"


def test_echec_bloque_la_publication_et_alerte_une_fois(banc: Banc) -> None:
    banc.panne = RuntimeError("panne")
    assert banc.jouer(["2026-07-17"])["statut"] == "echec"
    assert ("batch.safety_score", "2026-07-17") not in banc.appels
    assert banc.jouer([])["statut"] == "echec"  # collectée mais jamais publiée : on réessaie
    assert banc.alertes() == ["2026-07-17"]

    banc.panne = None
    assert banc.jouer([])["publiees"] == ["2026-07-17"]
    assert banc.runs.docs["2026-07-17"]["erreur"] is None


def test_bulletin_refuse_ne_bloque_pas_les_autres(banc: Banc) -> None:
    bilan = banc.jouer(["2026-07-17"], refusees={"2026-07-16": "date imprimée fausse"})
    assert bilan["publiees"] == ["2026-07-17"]
    assert banc.runs.docs["2026-07-16"]["statut"] == "echec"
    assert banc.alertes() == ["2026-07-16"]


def test_retard_signale_une_seule_fois_apres_cinq_jours(banc: Banc) -> None:
    for _ in range(2):
        banc.jouer([], en_attente=("2026-07-10", "2026-07-16"))
    assert banc.alertes() == ["2026-07-10"]


def test_planification() -> None:
    async def lire() -> list:
        source = LabelScheduleSource(batch.broker)
        await source.startup()
        return await source.get_schedules()

    planifiees = [(t.task_name, t.cron) for t in asyncio.run(lire())]
    assert planifiees == [("batch.du_soir", "0 7,13,17,19,21 * * *")]
