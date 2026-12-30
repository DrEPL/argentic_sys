"""Tests des dates d'écriture ``created_at`` et ``updated_at`` (MongoDB requis)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from bson import ObjectId
from pymongo import MongoClient
from pymongo.collection import Collection

from brvm_scraper import config
from brvm_scraper.horodatage import COLLECTIONS, completer, ecrire

from .test_storage import needs_mongo

pytestmark = needs_mongo
CLE = {"ticker": "TSTA"}
ANCIENNE = datetime(2026, 1, 1)


@pytest.fixture
def lignes() -> Iterator[Collection]:
    client: MongoClient = MongoClient(config.MONGO_URI)
    client.drop_database("brvm_test_horodatage")
    yield client["brvm_test_horodatage"]["dividends"]
    client.drop_database("brvm_test_horodatage")
    client.close()


def _ligne(lignes: Collection) -> dict:
    ligne = lignes.find_one(CLE)
    assert ligne is not None
    return ligne


def _vieillir(lignes: Collection) -> None:
    lignes.update_one(CLE, {"$set": {"created_at": ANCIENNE, "updated_at": ANCIENNE}})


@pytest.mark.parametrize("remplacer", [True, False])
def test_updated_at_suit_les_vrais_changements(lignes: Collection, remplacer: bool) -> None:
    champs = {**CLE, "net": 10.0, "boc": {"net": 10.0, "seance": ANCIENNE}, "brut": None}
    lignes.bulk_write([ecrire(CLE, champs, remplacer)])
    creee = _ligne(lignes)
    assert creee["created_at"] == creee["updated_at"]
    assert datetime.now(UTC).replace(tzinfo=None) - creee["created_at"] < timedelta(minutes=5)

    _vieillir(lignes)
    lignes.bulk_write([ecrire(CLE, champs, remplacer)])
    assert _ligne(lignes) == creee | {"created_at": ANCIENNE, "updated_at": ANCIENNE}

    lignes.bulk_write([ecrire(CLE, champs | {"net": 11.0}, remplacer)])
    corrigee = _ligne(lignes)
    assert (corrigee["net"], corrigee["created_at"]) == (11.0, ANCIENNE)
    assert corrigee["updated_at"] > ANCIENNE


def test_champs_absents_gardes_ou_retires(lignes: Collection) -> None:
    lignes.bulk_write([ecrire(CLE, {**CLE, "net": 10.0, "brut": 12.0})])
    lignes.bulk_write([ecrire(CLE, {**CLE, "net": 10.0})])
    assert _ligne(lignes)["brut"] == 12.0
    _vieillir(lignes)
    lignes.bulk_write([ecrire(CLE, {**CLE, "net": 10.0}, remplacer=True)])
    assert "brut" not in _ligne(lignes) and _ligne(lignes)["updated_at"] > ANCIENNE


def test_champ_ignore_mis_a_jour_sans_dater(lignes: Collection) -> None:
    lignes.bulk_write([ecrire(CLE, {**CLE, "bnpa": 5.0, "per": 8.0}, True, ignorer=("per",))])
    _vieillir(lignes)
    lignes.bulk_write([ecrire(CLE, {**CLE, "bnpa": 5.0, "per": 9.0}, True, ignorer=("per",))])
    assert (_ligne(lignes)["per"], _ligne(lignes)["updated_at"]) == (9.0, ANCIENNE)


@pytest.mark.parametrize("net", [10.0, 11.0])
def test_ligne_ancienne_reecrite_avant_d_etre_datee(lignes: Collection, net: float) -> None:
    lignes.insert_one({"_id": ObjectId.from_datetime(ANCIENNE), **CLE, "net": 10.0})
    lignes.bulk_write([ecrire(CLE, {"net": net})])
    assert _ligne(lignes)["created_at"] == ANCIENNE < _ligne(lignes)["updated_at"]


def test_ligne_absente_non_creee(lignes: Collection) -> None:
    lignes.bulk_write([ecrire(CLE, {"net": 10.0}, creer=False)])
    assert lignes.count_documents({}) == 0


def test_lignes_anciennes_datees_une_fois(lignes: Collection) -> None:
    identifiant = ObjectId.from_datetime(ANCIENNE)
    lignes.insert_one({"_id": identifiant, **CLE})
    assert completer(lignes.database) == dict.fromkeys(COLLECTIONS, 0) | {"dividends": 1}
    ligne = _ligne(lignes)
    assert ligne["created_at"] == ANCIENNE and ligne["updated_at"] > ANCIENNE
    assert sum(completer(lignes.database).values()) == 0
