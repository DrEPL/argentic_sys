"""Tests de l'état des données (MongoDB requis)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from brvm_scraper.boc import INDICES
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from brvm_agents import etat
from brvm_agents.config import MONGO_URI

NOM_BASE = "brvm_test_etat"
SEANCE, JOUR = datetime(2026, 12, 28), datetime(2026, 12, 30)
REFERENCES = ["avis et dividendes", "notations", "fondamentaux", "cours du dollar"]


@pytest.fixture
def db() -> Iterator[Database]:
    client: MongoClient = MongoClient(MONGO_URI, serverSelectionTimeoutMS=800)
    try:
        client.drop_database(NOM_BASE)
    except PyMongoError:
        pytest.skip("MongoDB non disponible")
    base = client[NOM_BASE]
    _remplir(base)
    yield base
    client.drop_database(NOM_BASE)
    client.close()


def _remplir(db: Database) -> None:
    """Une base complète et à jour : deux titres cotés, un suspendu, une obligation notée."""
    suspension = [{"statut": "suspendu", "depuis": datetime(2026, 9, 16)}]
    complets = {"nombre_actions": 100, "flottant_pct": 20.0}
    db["instruments"].insert_many(
        [
            {"ticker": "TSTA", **complets},
            {"ticker": "TSTB", **complets},
            {"ticker": "TSTS", **complets, "statuts": suspension},
        ]
    )
    for collection in ("market_data", "ohlcv_daily", "indicators", "predictions", "risk_scores"):
        db[collection].insert_many([{"ticker": t, "date": SEANCE} for t in ("TSTA", "TSTB")])
    db["data_quality"].insert_many(
        [
            {"ticker": "TSTA", "date": SEANCE, "score": 90},
            {"ticker": "TSTB", "date": SEANCE, "score": 90},
            {"ticker": "TSTS", "date": SEANCE + timedelta(days=1), "journal": []},
        ]
    )
    db["indices_daily"].insert_many([{"ticker": code, "date": SEANCE} for code in INDICES])
    db["bonds"].insert_one(
        {
            "code": "TPCI.O1",
            "date": SEANCE,
            "echeance": datetime(2030, 1, 1),
            "type": "souveraine",
            "emetteur": "Côte d'Ivoire",
        }
    )
    db["bond_scores"].insert_one({"code": "TPCI.O1", "date": SEANCE, "note": 70.0, "motif": None})
    db["notations"].insert_one({"emetteur": "Côte d'Ivoire", "date": SEANCE, "fin_validite": None})
    db["corporate_events"].insert_one({"published_at": SEANCE})
    db["dividends"].insert_one(
        {
            "ticker": "TSTA",
            "date_paiement": datetime(2026, 7, 1),
            "origine_montant": "avis",
            "confirme": None,
        }
    )
    db["fundamentals"].insert_many(
        [{"ticker": t, "exercice": 2025, "releve_le": SEANCE} for t in ("TSTA", "TSTB")]
    )
    db["exchange_rates"].insert_one({"devise": "USD", "date": SEANCE, "fcfa": 614.36})
    db["batch_runs"].insert_one({"_id": "2026-12-28", "maj": SEANCE + timedelta(hours=17)})


def _etat(db: Database, jeu: str) -> dict:
    doc = db[etat.COLLECTION].find_one({"_id": jeu})
    assert doc is not None
    return doc


def test_tout_est_a_jour(db: Database) -> None:
    assert etat.controler(db, JOUR, REFERENCES) == []
    assert {d["statut"] for d in db[etat.COLLECTION].find()} == {"a_jour"}
    cotations = _etat(db, "cotations")
    assert (cotations["presents"], cotations["attendus"]) == (2, 2)  # sans le titre suspendu
    assert cotations["mis_a_jour"] == SEANCE + timedelta(hours=17)
    assert _etat(db, "dollar")["mis_a_jour"] is not None
    assert _etat(db, "dollar")["attendus"] is None


def test_indice_manquant_signale_une_seule_fois(db: Database) -> None:
    db["indices_daily"].delete_one({"ticker": "BRVM-EN"})
    assert etat.controler(db, JOUR, REFERENCES) == ["indices : 10 sur 11, manquent BRVM-EN"]
    assert etat.controler(db, JOUR, REFERENCES) == []
    # Rétabli, puis de nouveau absent : nouvelle alerte.
    db["indices_daily"].insert_one({"ticker": "BRVM-EN", "date": SEANCE})
    assert etat.controler(db, JOUR, REFERENCES) == []
    db["indices_daily"].delete_one({"ticker": "BRVM-EN"})
    assert len(etat.controler(db, JOUR, REFERENCES)) == 1


def test_calcul_reste_a_la_seance_precedente(db: Database) -> None:
    db["risk_scores"].update_many({}, {"$set": {"date": datetime(2026, 12, 24)}})
    assert etat.controler(db, JOUR, REFERENCES) == [
        "Safety Score en retard : données au 24/12/2026"
    ]


def test_source_publique_arretee(db: Database) -> None:
    # Le dépôt répond toujours, mais ne publie plus de nouvel avis.
    db["corporate_events"].update_many({}, {"$set": {"published_at": datetime(2026, 12, 1)}})
    messages = etat.controler(db, JOUR, REFERENCES)
    assert len(messages) == 1
    assert messages[0].startswith("avis officiels en retard : données au 01/12/2026, mise à jour")


def test_mise_a_jour_en_echec_depuis_trois_jours(db: Database) -> None:
    etat.controler(db, JOUR, REFERENCES)
    ancienne = {"$set": {"mis_a_jour": JOUR - timedelta(days=4)}}
    db[etat.COLLECTION].update_one({"_id": "fondamentaux"}, ancienne)
    reussies = [r for r in REFERENCES if r != "fondamentaux"]
    assert etat.controler(db, JOUR, reussies) == [
        "fondamentaux en retard : données au 28/12/2026, mise à jour le 26/12/2026"
    ]


def test_note_expiree_sans_alerte(db: Database) -> None:
    db["notations"].update_one({}, {"$set": {"fin_validite": datetime(2026, 10, 31)}})
    assert etat.controler(db, JOUR, REFERENCES) == []
    assert _etat(db, "notations")["manquants"] == ["Côte d'Ivoire"]


def test_obligations_sans_note(db: Database) -> None:
    db["bond_scores"].insert_many(
        [
            {"code": "TPCI.O2", "date": SEANCE, "note": None, "motif": "proche_echeance"},
            {"code": "FCAGS.O1", "date": SEANCE, "note": None, "motif": "sans_note_agence"},
        ]
    )
    assert etat.controler(db, JOUR, REFERENCES) == [
        "notes de risque des obligations : 1 sur 2, manquent FCAGS.O1"
    ]


def test_note_propre_a_une_obligation(db: Database) -> None:
    db["bonds"].insert_one(
        {
            "code": "NRMC.O1",
            "date": SEANCE,
            "echeance": datetime(2029, 1, 1),
            "type": "entreprise",
            "emetteur": "Nourmony Holding",
        }
    )
    etat.controler(db, JOUR, REFERENCES)
    assert _etat(db, "notations")["manquants"] == ["Nourmony Holding"]
    db["notations"].insert_one({"emetteur": "NRMC.O1", "date": SEANCE, "fin_validite": None})
    etat.controler(db, JOUR, REFERENCES)
    assert _etat(db, "notations")["manquants"] == []


def test_base_vide(db: Database) -> None:
    for collection in db.list_collection_names():
        db[collection].delete_many({})
    messages = etat.controler(db, JOUR)
    assert len(messages) == len(etat.JEUX) and "cotations du bulletin en retard" in messages[0]
