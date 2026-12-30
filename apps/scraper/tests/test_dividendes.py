"""Tests des dividendes (ceux qui lisent la base nécessitent MongoDB)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from pymongo import MongoClient
from pymongo.database import Database

from brvm_scraper import config
from brvm_scraper.dividendes import (
    anomalies_dates,
    lire_fiches,
    lire_paiement,
    noter_operations,
    ranger_dividendes,
)

from .test_storage import needs_mongo

SEANCE = datetime(2026, 7, 16)
# Textes réels des bulletins de juin et juillet 2026.
SIB = (
    "Paiement de dividendes de 425 F CFA par action (IRVM applicable de 12 % pour les personnes "
    "physiques et 10 % pour les personnes morales), le 31/07/2026"
)
ETI = "Paiement de dividendes de {} net par action, le 30/06/2026"


def _source(**champs: object) -> dict:
    base = {
        "ticker": "SIBC",
        "exercice": 2025,
        "devise": "FCFA",
        "dividende_brut": None,
        "dividende_net": 374.0,
        "dividende_net_taux_pct": None,
        "dividende_net_source": "calendrier_brvm",
        "dividende_calendrier": 374.0,
        "date_annonce": "2026-06-23",
        "date_detachement": "2026-07-30",
        "date_paiement": "2026-07-31",
        "document_url": "https://www.brvm.org/a.pdf",
    }
    return {**base, **champs}


def _blob(*fiches: dict) -> bytes:
    return json.dumps({"all": list(fiches)}).encode()


def test_paiement_annonce_en_brut_ou_en_net() -> None:
    brut = lire_paiement(SIB)
    assert brut is not None
    assert (brut["brut"], brut["net"], brut["taux_retenue_pct"]) == (425, 374, 12)
    assert brut["date_paiement"] == datetime(2026, 7, 31)

    net = lire_paiement("Paiement de dividendes de 2 164,1709 F CFA net par action, le 03/08/2026")
    assert net is not None and (net["brut"], net["net"]) == (None, 2164.1709)
    cents = lire_paiement(ETI.format("0,16 cents de dollars"))
    assert cents is not None and cents["devise"] == "USD_CENT"


@pytest.mark.parametrize(
    "texte",
    [
        "Première cotation - TPTG 6,50 % 2026-2031 (TPTG.O7) - Première cotation le 22 décembre",
        "Paiement de dividendes de 425 F CFA par action, le 31/07/2026",  # ni brut ni net
    ],
)
def test_paiement_non_reconnu(texte: str) -> None:
    assert lire_paiement(texte) is None


def test_montant_du_calendrier_non_verifie() -> None:
    champs = {"dividende_net": None, "dividende_calendrier": 1710.0, "date_annonce": None}
    (fiche,) = lire_fiches(_blob(_source(**champs, dividende_net_source="non_verifie")))
    assert (fiche["brut"], fiche["net"], fiche["montant_non_verifie"]) == (None, None, 1710)
    assert fiche["date_annonce"] is None


def test_dates_incoherentes() -> None:
    (correcte,) = lire_fiches(_blob(_source()))
    assert anomalies_dates(correcte) == []
    # SOGB, exercice 2025 : détachement un dimanche, avant même l'avis.
    (sogb,) = lire_fiches(_blob(_source(date_annonce="2026-07-22", date_detachement="2026-07-05")))
    assert anomalies_dates(sogb) == ["detachement_avant_annonce", "detachement_un_week_end"]
    (inverse,) = lire_fiches(_blob(_source(date_detachement="2026-07-31")))
    assert anomalies_dates(inverse) == ["detachement_pas_avant_paiement"]
    # Paiement connu du seul BOC : ni annonce ni détachement.
    assert anomalies_dates({"date_paiement": datetime(2026, 7, 31)}) == []


@pytest.fixture
def db() -> Iterator[Database]:
    client: MongoClient = MongoClient(config.MONGO_URI)
    nom = "brvm_test_dividendes"
    client.drop_database(nom)
    base = client[nom]
    base["corporate_events"].insert_many(
        [
            {"ticker": "SIBC", "emetteur": "SIB"},
            {"ticker": "ETIT", "emetteur": "Ecobank TG"},
            {"ticker": "ETIT", "emetteur": "ECOBANK TG"},
            {"ticker": "ECOC", "emetteur": "ECOBANK TG"},  # erreur isolée du registre
        ]
    )
    yield base
    client.drop_database(nom)
    client.close()


def _fiche(db: Database, ticker: str, exercice: int = 2025) -> dict:
    fiche = db["dividends"].find_one({"ticker": ticker, "exercice": exercice})
    assert fiche is not None
    return fiche


@needs_mongo
def test_le_boc_complete_la_fiche_sans_toucher_a_un_avis(db: Database) -> None:
    avis = _source(ticker="ETIT", dividende_net=0.95, dividende_net_source="avis_pdf")
    avis["date_paiement"] = "2026-06-30"
    ranger_dividendes(db, _blob(_source(), avis))
    operations = [("SIB", SIB), ("ECOBANK TG", ETI.format("0,9184 F CFA"))]
    assert noter_operations(db, operations, SEANCE) == []
    for _ in range(2):  # avant et après une nouvelle synchronisation
        sib, eti = _fiche(db, "SIBC"), _fiche(db, "ETIT")
        assert (sib["brut"], sib["net"], sib["origine_montant"]) == (425, 374, "boc")
        assert sib["date_detachement"] == datetime(2026, 7, 30)
        assert (eti["net"], eti["boc"]["net"], eti["origine_montant"]) == (0.95, 0.9184, "avis")
        assert ranger_dividendes(db, _blob(_source(), avis))["avec_brut"] == 1


@needs_mongo
def test_annonce_corrigee_puis_connue_du_depot(db: Database) -> None:
    # Montants publiés tour à tour par la BRVM pour le même paiement ; bulletins dans le désordre.
    for jour, montant in ((26, "0,9 F CFA"), (29, "0,9184 F CFA"), (22, "0,16 cents de dollars")):
        noter_operations(db, [("ECOBANK TG", ETI.format(montant))], datetime(2026, 6, jour))
    assert db["dividends"].count_documents({}) == 1
    assert _fiche(db, "ETIT")["net"] == 0.9184

    # Le dépôt public range le même paiement sous un autre exercice : une seule fiche reste.
    champs = {"exercice": 2024, "dividende_net": 0.9, "date_paiement": "2026-06-30"}
    assert ranger_dividendes(db, _blob(_source(ticker="ETIT", **champs)))["fiches"] == 1
    assert _fiche(db, "ETIT", 2024)["net"] == 0.9184
    assert db["dividends"].count_documents({}) == 1


@needs_mongo
def test_annonce_repetee_ne_date_pas_la_fiche(db: Database) -> None:
    ancienne, lendemain = datetime(2026, 1, 1), SEANCE + timedelta(days=1)
    noter_operations(db, [("SIB", SIB)], SEANCE)
    db["dividends"].update_many({}, {"$set": {"updated_at": ancienne}})
    noter_operations(db, [("SIB", SIB)], lendemain)
    fiche = _fiche(db, "SIBC")
    assert (fiche["boc"]["seance"], fiche["updated_at"]) == (lendemain, ancienne)
    noter_operations(db, [("SIB", SIB.replace("425", "430"))], lendemain)
    assert _fiche(db, "SIBC")["brut"] == 430 and _fiche(db, "SIBC")["updated_at"] > ancienne


@needs_mongo
def test_annonces_a_verifier(db: Database) -> None:
    ranger_dividendes(db, _blob(_source(date_paiement="2026-03-02", dividende_net=50.0)))
    illisible = "Paiement de dividendes exceptionnels de 642 F CFA par action, le 30/09/2026"
    operations = [
        ("SIB", SIB),  # second paiement du même exercice, d'un autre montant
        ("SIB", illisible),
        ("INCONNU", SIB),
        ("ETAT DU TOGO", "Première cotation - TPTG 6,50 % 2026-2031"),
    ]
    assert noter_operations(db, operations, SEANCE) == [
        f"SIB : {SIB}",
        f"SIB : {illisible}",
        f"INCONNU : {SIB}",
    ]
    assert _fiche(db, "SIBC")["net"] == 50


@needs_mongo
def test_net_confirme_par_le_dernier_dividende_paye(db: Database) -> None:
    def _cours(ticker: str, net: float, jour: datetime) -> dict:
        return {
            "ticker": ticker,
            "date": SEANCE,
            "dernier_dividende_net": net,
            "dernier_dividende_date": jour,
        }

    db["market_data"].insert_many(
        [
            _cours("SIBC", 374.3, datetime(2026, 7, 31)),
            _cours("FTSC", 1726.56, datetime(2026, 7, 31)),
            _cours("ETIT", 0.6, datetime(2023, 6, 8)),
        ]
    )
    blob = _blob(_source(), _source(ticker="FTSC", dividende_net=1161.6), _source(ticker="ETIT"))
    bilan = ranger_dividendes(db, blob)
    assert (bilan["confirmees"], bilan["en_desaccord"]) == (1, 1)
    assert _fiche(db, "SIBC")["confirme"] is True
    assert (_fiche(db, "FTSC")["confirme"], _fiche(db, "FTSC")["net_boc"]) == (False, 1726.56)
    assert _fiche(db, "ETIT")["confirme"] is None


@needs_mongo
def test_montant_ramene_au_titre_d_aujourd_hui(db: Database) -> None:
    db["corporate_events"].insert_one(
        {
            "ticker": "SIBC",
            "emetteur": "SIB",
            "famille": "capital",
            "categorie": "stock_split",
            "titre": "SIB : deux (2) actions nouvelles pour une (1) ancienne",
            "numero": "1-2026",
            "date_effet": datetime(2026, 1, 5),
        }
    )
    anciennes = {"date_detachement": "2025-07-30", "date_paiement": "2025-07-31"}
    paye = {"ticker": "SIBC", "date": SEANCE, "dernier_dividende_date": datetime(2025, 7, 31)}
    db["market_data"].insert_one({**paye, "dernier_dividende_net": 50.0})
    ranger_dividendes(db, _blob(_source(), _source(exercice=2024, dividende_net=100, **anciennes)))
    assert _fiche(db, "SIBC", 2024)["facteur_ajustement"] == 0.5
    # Le BOC divise aussi l'ancien dividende.
    assert _fiche(db, "SIBC", 2024)["confirme"] is True
    assert _fiche(db, "SIBC")["facteur_ajustement"] == 1
