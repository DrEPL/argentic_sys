"""Tests des notations d'émetteurs."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest
from pymongo import MongoClient
from pymongo.database import Database

from brvm_scraper import config, notations
from brvm_scraper.bonds import _EMETTEURS
from brvm_scraper.notations import CLE, actualiser, lire_fiche_bloomfield, lire_fichier

from .test_storage import needs_mongo

FICHE = """Fiche de notation financière Validité : Juin 2026 à Mai 2027
Catégorie Échelle de Monnaie {colonnes} Date d'exp. Perspective
de valeurs notation
Long Terme monnaie locale F CFA {longs} 31/05/2027 Stable
Court Terme Monnaie locale CFA {courts} 31/05/2027 Négative
Bloomfield Investment
"""


@pytest.fixture
def db() -> Iterator[Database]:
    client: MongoClient = MongoClient(config.MONGO_URI)
    nom = "brvm_test_notations"
    client.drop_database(nom)
    yield client[nom]
    client.drop_database(nom)
    client.close()


def test_fichier_tenu_a_la_main() -> None:
    notes = lire_fichier()
    assert len({tuple(n[c] for c in CLE) for n in notes}) == len(notes)
    assert all(n["long_terme"] and n["date"] and n["source"].startswith("https://") for n in notes)
    # Les sept États qui empruntent à la BRVM ont tous au moins une note.
    etats = {_EMETTEURS[p] for p in ("EOM", "EOS", "TPBF", "TPBJ", "TPCI", "TPNE", "TPTG")}
    assert etats <= {n["emetteur"] for n in notes}


@pytest.mark.parametrize(
    ("colonnes", "longs", "courts"),
    [("Note actu. Note Préc.", "AA- A+", "A1+ N/A"), ("Note préc. Note actu.", "A+ AA-", "A1 A1+")],
)
def test_fiche_bloomfield(colonnes: str, longs: str, courts: str) -> None:
    assert lire_fiche_bloomfield(FICHE.format(colonnes=colonnes, longs=longs, courts=courts)) == {
        "agence": "Bloomfield",
        "echelle": "monnaie locale",
        "long_terme": "AA-",
        "court_terme": "A1+",
        "perspective": "Stable",
        "fin_validite": datetime(2027, 5, 31),
    }


@pytest.mark.parametrize(
    ("avant", "apres"),
    [("monnaie locale F CFA", "En monnaie locale CFA"), ("Terme monnaie locale", "Terme")],
)
def test_presentations_de_la_monnaie(avant: str, apres: str) -> None:
    texte = FICHE.format(colonnes="Note actu. Note Préc.", longs="AA AA", courts="A1 A1")
    fiche = lire_fiche_bloomfield(re.sub(avant, apres, texte, flags=re.IGNORECASE))
    assert fiche and (fiche["long_terme"], fiche["court_terme"]) == ("AA", "A1")


def test_fiche_non_reconnue() -> None:
    assert lire_fiche_bloomfield("GCR : note de long terme Régionale AAA Stable") is None
    illisible = FICHE.format(colonnes="Note actu. Note Préc.", longs="*** A+", courts="A1 A1")
    assert lire_fiche_bloomfield(illisible) is None


@needs_mongo
def test_actualiser(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    def avis(numero: int, jour: datetime, famille: str = "notation") -> dict[str, Any]:
        document = f"https://brvm/{numero}.pdf"
        return {
            "_id": numero,
            "ticker": "SIBC",
            "famille": famille,
            "published_at": jour,
            "document": document,
        }

    lus: list[str] = []

    def lire(session: object, fiche: dict[str, Any]) -> dict[str, Any] | None:
        lus.append(fiche["document"])
        if fiche["_id"] == 3:
            return None
        commun = {"emetteur": fiche["ticker"], "date": fiche["published_at"], "source": "a.pdf"}
        note = lire_fiche_bloomfield(
            FICHE.format(colonnes="Note actu. Note Préc.", longs="AA AA-", courts="A1 A1")
        )
        return note and note | commun

    monkeypatch.setattr(notations, "_lire_avis", lire)
    recent = datetime(2027, 4, 20)
    db["corporate_events"].insert_many(
        [
            avis(1, datetime(2026, 4, 22)),  # déjà dans le fichier
            avis(2, recent),
            avis(3, recent),
            avis(4, recent, "dividende"),
        ]
    )
    assert actualiser(db) == ["https://brvm/3.pdf"]
    assert actualiser(db) == []  # un avis n'est lu et signalé qu'une fois
    assert lus == ["https://brvm/2.pdf", "https://brvm/3.pdf"]
    assert db["notations"].count_documents({}) == len(lire_fichier()) + 1
    derniere = db["notations"].find_one({"emetteur": "SIBC"}, sort=[("date", -1)])
    assert derniere is not None and derniere["long_terme"] == "AA"
