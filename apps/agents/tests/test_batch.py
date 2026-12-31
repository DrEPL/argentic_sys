"""Tests de l'enchaînement du batch, avec une base et un Redis factices."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import pytest
from taskiq.schedule_sources import LabelScheduleSource

from brvm_agents import batch

CALCULS = [
    "batch.indicateurs",
    "batch.fiabilite",
    "batch.volatilite",
    "batch.obligations",
    "batch.safety_score",
]


class FauxRuns:
    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}

    def find_one(self, cle: dict) -> dict | None:
        return self.docs.get(cle["_id"])

    def find(self, filtre: dict) -> list[dict]:
        return [
            d
            for i, d in self.docs.items()
            if i in filtre["_id"]["$in"] and d["statut"] == filtre["statut"]
        ]

    def update_one(self, cle: dict, maj: dict, upsert: bool) -> None:
        self.docs[cle["_id"]] = {**self.docs.get(cle["_id"], cle), **maj["$set"]}


class FauxRedis:
    def __init__(self) -> None:
        self.publies: list[tuple[str, dict]] = []

    async def publish(self, canal: str, message: str) -> None:
        self.publies.append((canal, json.loads(message)))


class FausseBoite:
    def __init__(self) -> None:
        self.docs: dict[str, dict[str, Any]] = {}

    def update_one(self, cle: dict, maj: dict, upsert: bool) -> None:
        self.docs.setdefault(cle["_id"], maj["$setOnInsert"])

    def delete_many(self, filtre: dict) -> None:
        motif = filtre["_id"]["$regex"]
        self.docs = {i: d for i, d in self.docs.items() if d["envoyee"] or not re.match(motif, i)}


class Banc:
    """Exécute la chaîne avec des étapes simulées et note l'ordre des appels."""

    def __init__(self) -> None:
        self.runs, self.redis, self.boite = FauxRuns(), FauxRedis(), FausseBoite()
        self.appels: list[tuple[str, str]] = []
        self.disponibles: list[str] = []
        self.panne: Exception | None = None
        self.anomalies: dict[str, list[str]] = {}
        self.statuts: list[dict[str, str]] = []
        self.annonces: list[str] = []
        self.ecart_capitalisation: str | None = None
        self.devenus_fragiles: list[str] = []

    def jouer(
        self,
        nouvelles: list[str],
        en_attente: tuple[str, ...] = (),
        refusees: dict[str, str] | None = None,
        site: str | None = None,
    ) -> dict[str, Any]:
        self.appels.clear()
        self.disponibles = sorted({*self.disponibles, *nouvelles})

        async def lancer(etape: batch.Etape, delai: float, *args: Any) -> Any:
            if etape.task_name == "batch.collecte":
                return {
                    "seances": [
                        {
                            "seance": j,
                            "anomalies": self.anomalies,
                            "dividendes_a_verifier": self.annonces,
                            "ecart_capitalisation": self.ecart_capitalisation,
                        }
                        for j in nouvelles
                    ],
                    "disponibles": self.disponibles,
                    "en_attente": list(en_attente),
                    "refusees": refusees or {},
                    "panne": site,
                    "statuts": self.statuts,
                }
            self.appels.append((etape.task_name, args[0]))
            if self.panne and etape.task_name == "batch.fiabilite":
                raise self.panne
            return {"devenus_fragiles": self.devenus_fragiles}

        return asyncio.run(
            batch._enchainer(
                self.runs,  # ty: ignore[invalid-argument-type]
                self.boite,  # ty: ignore[invalid-argument-type]
                self.redis,  # ty: ignore[invalid-argument-type]
                "2026-07-17",
                False,
                lancer,
            )
        )

    def alertes(self) -> list[str]:
        return [d["seance"] for d in self.boite.docs.values()]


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


def test_retard_fini_avant_l_envoi_non_signale(banc: Banc) -> None:
    banc.jouer([], en_attente=("2026-07-08", "2026-07-09", "2026-07-10"))
    banc.boite.docs[batch.CLE_RETARD + "2026-07-08"]["envoyee"] = True
    banc.jouer(["2026-07-08", "2026-07-09"], refusees={"2026-07-10": "date imprimée fausse"})
    # Une alerte envoyée reste dans l'historique ; un bulletin refusé a sa propre alerte.
    assert [(d["seance"], d["message"][:16]) for d in banc.boite.docs.values()] == [
        ("2026-07-08", "bulletin toujour"),
        ("2026-07-10", "date imprimée fa"),
    ]


def test_panne_du_site_signalee_le_jour_meme_une_fois(banc: Banc) -> None:
    for _ in range(2):
        assert banc.jouer([], site="code HTTP 503")["statut"] == "panne_source"
    assert banc.alertes() == ["2026-07-17"]


def test_panne_finie_avant_l_envoi_non_signalee(banc: Banc) -> None:
    banc.jouer([], site="connexion impossible")
    assert banc.jouer([])["statut"] == "rien_de_neuf"
    assert banc.alertes() == []

    banc.jouer([], site="connexion impossible")
    banc.boite.docs[batch.CLE_PANNE + "2026-07-17"]["envoyee"] = True
    banc.jouer([])
    assert banc.alertes() == ["2026-07-17"]  # une alerte envoyée reste dans l'historique


def test_titres_a_probleme_signales_une_fois_par_mois(banc: Banc) -> None:
    banc.anomalies = {
        "TSTA": ["rupture_de_serie"],
        "TSTB": ["ecart_cours_precedent"],
        "TSTD": ["saut_inexplique"],
    }
    banc.devenus_fragiles = ["TSTC"]
    banc.jouer(["2026-07-16", "2026-07-17"])
    messages = [d["message"] for d in banc.boite.docs.values()]
    assert messages == [
        f"TSTA : {batch.MESSAGES_SERIE['rupture_de_serie']}",
        f"TSTD : {batch.MESSAGES_SERIE['saut_inexplique']}",
        f"TSTC : {batch.MESSAGE_FRAGILE}",
    ]


def test_changement_de_statut_signale(banc: Banc) -> None:
    banc.statuts = [{"ticker": "SEMC", "statut": "suspendu", "depuis": "2026-07-16"}]
    banc.jouer(["2026-07-17"])
    assert [(d["seance"], d["message"]) for d in banc.boite.docs.values()] == [
        ("2026-07-16", "SEMC : cotation suspendue")
    ]


def test_dividende_a_verifier_signale_une_fois(banc: Banc) -> None:
    banc.annonces = ["SIB : Paiement de dividendes exceptionnels"]
    banc.jouer(["2026-07-16", "2026-07-17"])
    assert [d["message"] for d in banc.boite.docs.values()] == [
        "dividende à vérifier dans le bulletin : SIB : Paiement de dividendes exceptionnels"
    ]


def test_ecart_de_capitalisation_signale_une_fois_par_mois(banc: Banc) -> None:
    banc.ecart_capitalisation = "nombre de titres inconnu : BBGC"
    banc.jouer(["2026-07-16", "2026-07-17"])
    assert [d["message"] for d in banc.boite.docs.values()] == ["nombre de titres inconnu : BBGC"]
    # Un autre motif n'est pas masqué par le premier.
    banc.ecart_capitalisation = "écart de +500 FCFA"
    banc.jouer(["2026-07-20"])
    assert len(banc.boite.docs) == 2


def test_reference_non_mise_a_jour_sans_bloquer(banc: Banc) -> None:
    async def lancer(etape: batch.Etape, delai: float, *args: Any) -> Any:
        if etape.task_name == "batch.avis":
            raise RuntimeError("dépôt public injoignable")
        if etape.task_name == "batch.etat":
            assert args == ("2026-07-17", ["notations", "fondamentaux", "cours du dollar"])
            return ["indices : 10 sur 11, manquent BRVM-EN"]
        return ["https://brvm/sonatel.pdf"] if etape.task_name == "batch.notations" else {}

    async def deux_passages() -> list[dict]:
        return [
            await batch._suivre_references(banc.boite, "2026-07-17", lancer)  # ty: ignore[invalid-argument-type]
            for _ in range(2)
        ]

    # L'échec des avis n'empêche pas de mettre à jour les fondamentaux.
    documents = ["https://brvm/sonatel.pdf"]
    attendu = {
        "avis et dividendes": None,
        "notations": documents,
        "fondamentaux": {},
        "cours du dollar": {},
    }
    assert asyncio.run(deux_passages()) == [attendu, attendu]
    # Le contrôle ne signale un jeu dégradé qu'une fois : ici, il est simulé à chaque passage.
    assert [d["message"] for d in banc.boite.docs.values()] == [
        "avis et dividendes : mise à jour impossible, dépôt public injoignable",
        "avis de notation à ajouter à notations.csv : https://brvm/sonatel.pdf",
        *["indices : 10 sur 11, manquent BRVM-EN"] * 2,
    ]


def test_base_injoignable_signalee_directement(monkeypatch: pytest.MonkeyPatch) -> None:
    async def executer(cible: object) -> dict:
        raise ConnectionError("MongoDB injoignable")

    envois: list[str] = []
    monkeypatch.setattr(batch, "executer", executer)
    monkeypatch.setattr(batch.alertes, "envoyer_email", lambda sujet, corps: envois.append(corps))
    with pytest.raises(ConnectionError):
        asyncio.run(batch.batch_du_soir.original_func())
    assert "MongoDB injoignable" in envois[0]


def test_planification() -> None:
    async def lire() -> list:
        source = LabelScheduleSource(batch.broker)
        await source.startup()
        return await source.get_schedules()

    planifiees = [(t.task_name, t.cron) for t in asyncio.run(lire())]
    assert planifiees == [("batch.du_soir", "0 7,13,17,19,21 * * *")]
