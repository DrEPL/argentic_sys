"""Tests des avis officiels (ceux qui lisent la base nécessitent MongoDB)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime

import pytest
from pymongo import MongoClient
from pymongo.database import Database

from brvm_scraper import avis, config, registre
from brvm_scraper.avis import archiver_pdf, lire_registre, mettre_a_jour, ranger_avis
from brvm_scraper.boc import SiteBRVMError
from brvm_scraper.registre import RegistreError

from .test_dividendes import _blob, _source
from .test_storage import needs_mongo

URL = "https://www.brvm.org/sites/default/files/"


def _evenement(rang: int, fichier: str | None = None, **champs: object) -> dict:
    base = {
        "id": f"brvm-{rang}",
        "ticker": "SICC",
        "issuer": "SICOR",
        "category": "communique",
        "title": "SICOR CI : Communiqué",
        "published_at": f"2026-09-{rang:02d}",
        "event_at": f"2026-09-{rang:02d}",
        "reference_at": f"2026-09-{rang:02d}",
        "date_role": "publication",
        "document_url": URL + (fichier or f"communique_{rang}.pdf"),
    }
    return {**base, **champs}


def _registre(*evenements: dict) -> bytes:
    return json.dumps({"events": list(evenements)}).encode()


def test_lire_registre() -> None:
    paiement = _evenement(
        1,
        # Année erronée dans le nom du fichier de la BRVM : celle de la publication l'emporte.
        "20250720_-_avis_ndeg211_brvmdg_-_paiement_de_dividendes.pdf",
        category="dividend_payment",
        event_at="2026-09-30",
        date_role="effective",
        fiscal_year=2025,
    )
    ancien = _evenement(
        2, category="inconnue", published_at=None, reference_at="2014-01-01", reference_year=2014
    )
    premier, second = lire_registre(_registre(paiement, ancien))
    assert (premier["famille"], premier["numero"]) == ("dividende", "211-2026")
    assert premier["published_at"] == datetime(2026, 9, 1)
    assert premier["date_effet"] == datetime(2026, 9, 30)
    assert (second["famille"], second["annee"]) == ("autre", 2014)
    assert second["published_at"] is second["date_effet"] is second["numero"] is None


class FauxObjets:
    """Remplace MinIO."""

    def __init__(self) -> None:
        self.cles: list[str] = []

    def save_object(self, key: str, data: bytes, content_type: str = "") -> str:
        self.cles.append(key)
        return key

    def source(self, key: str) -> dict:
        return {"key": key}


@pytest.fixture
def db() -> Iterator[Database]:
    client: MongoClient = MongoClient(config.MONGO_URI)
    nom = "brvm_test_avis"
    client.drop_database(nom)
    yield client[nom]
    client.drop_database(nom)
    client.close()


@needs_mongo
def test_ranger_avis_garde_l_archive_et_suit_le_registre(db: Database) -> None:
    lus = lire_registre(_registre(*[_evenement(i) for i in range(1, 21)]))
    assert len(ranger_avis(db, lus)) == 20
    db["corporate_events"].update_one({"_id": "brvm-1"}, {"$set": {"archive": {"key": "a"}}})

    nouvel = lire_registre(_registre(_evenement(21)))
    assert ranger_avis(db, lus[:19] + nouvel) == nouvel  # le 20e est retiré du registre
    assert db["corporate_events"].count_documents({}) == 20
    conserve = db["corporate_events"].find_one({"_id": "brvm-1"})
    assert conserve is not None and conserve["archive"] == {"key": "a"}

    for tronque in (lus[:10], []):
        with pytest.raises(RegistreError, match="incomplet"):
            ranger_avis(db, tronque)
    assert db["corporate_events"].count_documents({}) == 20


@needs_mongo
def test_archiver_pdf(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    evenements = [
        _evenement(1),
        _evenement(2, "retire.pdf"),
        _evenement(3, "panne.pdf"),
        _evenement(4, "commun.pdf"),
        _evenement(5, "commun.pdf"),
        _evenement(6, document_url="https://www.richbourse.com/avis"),
        _evenement(7, document_url=None),
    ]
    ranger_avis(db, lire_registre(_registre(*evenements)))
    demandes: list[str] = []

    def telecharger(session: object, url: str) -> bytes | None:
        demandes.append(url.removeprefix(URL))
        if url.endswith("panne.pdf"):
            raise SiteBRVMError("page reçue à la place du PDF")
        return None if url.endswith("retire.pdf") else b"%PDF"

    monkeypatch.setattr(avis, "telecharger_pdf", telecharger)
    objets = FauxObjets()
    assert archiver_pdf(db, objets, 3) == 1  # ty: ignore[invalid-argument-type]
    assert demandes == ["commun.pdf", "panne.pdf", "retire.pdf"]  # du plus récent au plus ancien
    assert db["corporate_events"].count_documents({"archive.key": "avis/commun.pdf"}) == 2

    demandes.clear()
    assert archiver_pdf(db, objets, 10) == 1  # ty: ignore[invalid-argument-type]
    assert demandes == ["communique_1.pdf", "panne.pdf"]  # celui qui échoue passe en dernier
    assert objets.cles == ["avis/commun.pdf", "avis/communique_1.pdf"]


@needs_mongo
def test_dividendes_archives_avant_les_rapports_annuels(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    evenements = [
        _evenement(1, "paiement.pdf", category="dividend_payment"),
        _evenement(2, "fractionnement.pdf", category="stock_split"),
        _evenement(3, "communique.pdf"),
        _evenement(4, "rapport_annuel.pdf", category="annual_report"),
    ]
    ranger_avis(db, lire_registre(_registre(*evenements)))
    monkeypatch.setattr(avis, "telecharger_pdf", lambda session, url: b"%PDF")
    objets = FauxObjets()
    archiver_pdf(db, objets, 10)  # ty: ignore[invalid-argument-type]
    assert objets.cles == [
        f"avis/{nom}.pdf" for nom in ("fractionnement", "paiement", "communique", "rapport_annuel")
    ]


@needs_mongo
def test_archivage_arrete_si_le_site_est_en_panne(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    ranger_avis(db, lire_registre(_registre(*[_evenement(i) for i in range(1, 10)])))
    demandes: list[str] = []

    def telecharger(session: object, url: str) -> bytes:
        demandes.append(url)
        raise SiteBRVMError("délai de réponse dépassé")

    monkeypatch.setattr(avis, "telecharger_pdf", telecharger)
    assert archiver_pdf(db, FauxObjets(), 10) == 0  # ty: ignore[invalid-argument-type]
    assert len(demandes) == avis.PANNES_MAX


@needs_mongo
def test_mise_a_jour_complete_les_statuts(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    fichiers = {
        "events.json": _registre(_evenement(1)),
        "dividendes.json": _blob(_source()),
    }
    monkeypatch.setattr(registre, "fetch_github", lambda chemin: fichiers.get(chemin))
    # Le BOC a déjà signalé la suspension ; son avis arrive au registre le lendemain.
    suspension = {"statut": "suspendu", "depuis": datetime(2026, 9, 16)}
    db["instruments"].insert_one({"ticker": "SICC", "statuts": [suspension]})
    db["ohlcv_daily"].insert_one({"ticker": "SICC", "date": datetime(2026, 9, 15)})
    objets = FauxObjets()
    assert mettre_a_jour(db, objets)["nouveaux"] == 1  # ty: ignore[invalid-argument-type]
    fiche = db["instruments"].find_one({"ticker": "SICC"})
    assert fiche is not None and fiche["statuts"] == [suspension]

    avis_268 = "20260916_-_avis_ndeg268_brvmdg_-_suspension_-_sicor_ci.pdf"
    fichiers["events.json"] = _registre(
        _evenement(1), _evenement(17, avis_268, category="trading_suspension")
    )
    mettre_a_jour(db, objets)  # ty: ignore[invalid-argument-type]
    fiche = db["instruments"].find_one({"ticker": "SICC"})
    assert fiche is not None
    assert fiche["statuts"] == [suspension | {"avis": "268-2026", "document": URL + avis_268}]
    # Sans demande explicite, aucun PDF n'est archivé : l'archive attend le serveur.
    assert objets.cles == ["github/harzat/events.json", "github/harzat/dividendes.json"] * 2

    del fichiers["dividendes.json"]
    with pytest.raises(RegistreError, match="injoignable"):
        mettre_a_jour(db, objets)  # ty: ignore[invalid-argument-type]
