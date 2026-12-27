"""Tests du statut de cotation (ceux qui lisent la base nécessitent MongoDB)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from pymongo import MongoClient
from pymongo.database import Database

from brvm_scraper import config
from brvm_scraper.statuts import (
    ABSENCES_RADIATION,
    ADMISSION,
    REPRISE,
    SUSPENSION,
    Avis,
    actualiser,
    charger_historique,
    lire_avis,
    prolonger,
    reconstituer,
)

from .test_storage import needs_mongo

J = [datetime(2026, 9, 1) + timedelta(days=i) for i in range(30)]
URL = "https://www.brvm.org/sites/default/files/"


def _avis(jour: datetime, categorie: str) -> Avis:
    return Avis(jour, "TSTA", categorie, "1-2026", "a.pdf")


def _lus(statuts: list[dict]) -> list[tuple[str, datetime]]:
    return [(s["statut"], s["depuis"]) for s in statuts]


def _evenement(fichier: str, categorie: str = SUSPENSION, **champs: object) -> dict:
    base = {"ticker": "SEMC", "category": categorie, "published_at": "2026-09-17"}
    return {**base, "document_url": URL + fichier, **champs}


def test_lire_avis_date_et_numero_du_fichier() -> None:
    evenements = [
        _evenement("20260916_-_avis_ndeg270_brvmdg_-_suspension.pdf"),
        _evenement("20201028_-_avis_180-2020_brvmdg_-_suspension.pdf"),
        _evenement("communique.pdf"),
        _evenement("20260916_-_avis_ndeg1.pdf", categorie="rating"),
        _evenement("20260916_-_avis_ndeg2.pdf", ticker=None),
    ]
    avis = lire_avis(json.dumps({"events": evenements}).encode())
    assert [(a.date, a.numero) for a in avis] == [
        (datetime(2020, 10, 28), "180-2020"),
        (datetime(2026, 9, 16), "270-2026"),
        (datetime(2026, 9, 17), None),
    ]


def test_suspension_a_partir_de_la_premiere_seance_sans_cours() -> None:
    # Le titre cote encore le jour de l'avis, puis plus du tout.
    statuts = reconstituer([_avis(J[5], SUSPENSION)], J[:6], J)
    assert _lus(statuts) == [("suspendu", J[6])]
    assert statuts[0]["avis"] == "1-2026"


def test_prolongation_puis_reprise_au_premier_cours_apres_l_avis() -> None:
    # Le cours isolé du 9e jour, avant l'avis de reprise, ne vaut pas reprise.
    avis = [_avis(J[5], SUSPENSION), _avis(J[8], SUSPENSION), _avis(J[12], REPRISE)]
    cours = [*J[:5], J[8], *J[14:]]
    assert _lus(reconstituer(avis[::2], cours, J)) == [("suspendu", J[5]), ("cote", J[14])]
    assert _lus(reconstituer(avis, [*J[:5], *J[14:]], J)) == [("suspendu", J[5]), ("cote", J[14])]


def test_reprise_sans_avis_au_cours_suivant() -> None:
    avis = [_avis(J[0], ADMISSION), _avis(J[5], SUSPENSION)]
    statuts = reconstituer(avis, [*J[:5], *J[9:]], J)
    assert _lus(statuts) == [("cote", J[0]), ("suspendu", J[5]), ("cote", J[9])]
    assert "avis" not in statuts[-1]


def test_bulletin_en_retard_remet_le_changement_a_sa_place() -> None:
    premier = prolonger([], [(J[0], "cote"), (J[2], "suspendu")])
    assert _lus(premier) == [("suspendu", J[2])]
    assert _lus(prolonger(premier, [(J[0], "cote"), (J[1], "suspendu"), (J[2], "suspendu")])) == [
        ("suspendu", J[1])
    ]


def test_le_boc_corrige_la_date_et_garde_l_avis() -> None:
    connu = [{"statut": "suspendu", "depuis": J[3], "avis": "1-2026", "document": "a.pdf"}]
    (statut,) = prolonger(connu, [(J[2], "cote"), (J[4], "suspendu")])
    assert (statut["depuis"], statut["avis"]) == (J[4], "1-2026")


def test_radiation_apres_plusieurs_bulletins_sans_le_titre() -> None:
    absent = [(j, None) for j in J[1 : 1 + ABSENCES_RADIATION]]
    assert prolonger([], [(J[0], "cote"), *absent[:-1], (J[9], "cote")]) == []
    assert _lus(prolonger([], [(J[0], "cote"), *absent])) == [("radie", J[1])]


@pytest.fixture
def db() -> Iterator[Database]:
    client: MongoClient = MongoClient(config.MONGO_URI)
    nom = "brvm_test_statuts"
    client.drop_database(nom)
    yield client[nom]
    client.drop_database(nom)
    client.close()


def _bulletins(db: Database, ticker: str, jours: list[datetime], *motifs: str) -> None:
    journal = [{"motif": m, "detail": ""} for m in motifs]
    db["data_quality"].insert_many(
        [{"ticker": ticker, "date": j, "journal": journal} for j in jours]
    )


@needs_mongo
def test_actualiser_signale_chaque_changement_une_fois(db: Database) -> None:
    db["instruments"].insert_many([{"ticker": t} for t in ("TSTA", "TSTB", "TSTC", "TSTD")])
    db["ohlcv_daily"].insert_many([{"ticker": t, "date": J[0]} for t in ("TSTA", "TSTB", "TSTC")])
    _bulletins(db, "TSTA", J[1:8])  # coté tout du long
    _bulletins(db, "TSTB", J[1:3])  # suspendu, avec un jour sans échange qui ne compte pas
    _bulletins(db, "TSTB", J[3:4], "non_cote")
    _bulletins(db, "TSTB", J[4:8], "suspendu")
    _bulletins(db, "TSTC", J[7:8], "suspendu")  # lu pour la première fois, mais titre ancien
    _bulletins(db, "TSTD", J[5:8])  # aucun cours avant : nouvelle admission
    assert actualiser(db, J[1]) == [
        {"ticker": "TSTB", "statut": "suspendu", "depuis": "2026-09-05"},
        {"ticker": "TSTC", "statut": "suspendu", "depuis": "2026-09-08"},
        {"ticker": "TSTD", "statut": "cote", "depuis": "2026-09-06"},
    ]
    assert actualiser(db, J[1]) == actualiser(db, J[5]) == actualiser(db, J[6]) == []


@needs_mongo
def test_charger_historique_relancable(db: Database) -> None:
    db["instruments"].insert_many([{"ticker": "SEMC", "nom": "Siem"}, {"ticker": "TSTA"}])
    db["ohlcv_daily"].insert_many([{"ticker": "SEMC", "date": j} for j in J[:15]])
    db["ohlcv_daily"].insert_many([{"ticker": "TSTA", "date": j} for j in J])
    _bulletins(db, "TSTA", J[20:])
    blob = json.dumps({"events": [_evenement("20260916_-_avis_ndeg270.pdf")]}).encode()
    for _ in range(2):
        historique = charger_historique(db, blob)
        assert list(historique) == ["SEMC"]
        assert _lus(historique["SEMC"]) == [("suspendu", datetime(2026, 9, 16))]
    fiche = db["instruments"].find_one({"ticker": "SEMC"})
    assert fiche is not None and fiche["nom"] == "Siem"
