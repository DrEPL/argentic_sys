"""Tests des séances en base : jour férié et barre écartée après coup (MongoDB requis)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime

import pandas as pd
import pytest
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from brvm_agents import safety
from brvm_agents.config import MONGO_URI
from brvm_agents.fiabilite import dividendes_non_confirmes, evaluer_et_stocker
from brvm_agents.indicateurs import calculer_et_stocker
from brvm_agents.safety import derniere_seance, noter_et_stocker, store_scores

NOM_BASE = "brvm_test_seances"


@pytest.fixture
def db() -> Iterator[Database]:
    client: MongoClient = MongoClient(MONGO_URI, serverSelectionTimeoutMS=800)
    try:
        client.drop_database(NOM_BASE)
    except PyMongoError:
        pytest.skip("MongoDB non disponible")
    yield client[NOM_BASE]
    client.drop_database(NOM_BASE)
    client.close()


JOURS = [j.to_pydatetime() for j in pd.bdate_range(end="2026-12-24", periods=300)]


def _serie(ticker: str, dates: list[datetime]) -> list[dict]:
    return [
        {
            "ticker": ticker,
            "date": j,
            **dict.fromkeys(("high", "low", "close"), 100.0 + i % 7),
            "volume": 10.0,
        }
        for i, j in enumerate(dates)
    ]


def _remplir(db: Database, *tickers: str) -> None:
    """Titres cotés à toutes les séances, avec le Composite et le BRVM-30."""
    for ticker in tickers:
        db["ohlcv_daily"].insert_many(_serie(ticker, JOURS))
    db["instruments"].insert_many([{"ticker": t} for t in tickers])
    db["indices_daily"].insert_many(_serie("BRVMC", JOURS) + _serie("BRVM30", JOURS))


def test_indice_un_jour_ferie_ne_compte_pas(db: Database) -> None:
    jours = JOURS
    ferie = datetime(2026, 12, 25)
    _remplir(db, "TSTA", "TSTB")
    db["indices_daily"].insert_many(_serie("BRVMC", [ferie]))

    assert derniere_seance(db) == jours[-1]
    assert len(noter_et_stocker(db, derniere_seance(db))) == 2
    evaluer_et_stocker(db, ferie)
    note = db["data_quality"].find_one({"ticker": "TSTA"})
    assert note is not None and note["penalites"]["dernier_cours_ancien"] == 0


def test_seuls_les_titres_suspendus_sont_exclus(db: Database) -> None:
    _remplir(db, "TSTA", "TSTB", "TSTS")
    suspension = [{"statut": "suspendu", "depuis": JOURS[-10]}]
    db["instruments"].update_one({"ticker": "TSTS"}, {"$set": {"statuts": suspension}})
    # TSTB est coté, mais n'a pas été échangé à la dernière séance.
    db["ohlcv_daily"].delete_one({"ticker": "TSTB", "date": JOURS[-1]})

    assert set(noter_et_stocker(db, JOURS[-11]).index) == {"TSTA", "TSTB", "TSTS"}
    assert set(noter_et_stocker(db, JOURS[-1]).index) == {"TSTA", "TSTB"}
    note = db["risk_scores"].find_one({"ticker": "TSTB", "date": JOURS[-1]})
    assert note is not None and note["frequence_cotation"] == round(251 / 252, 6)


def test_beta_contre_le_composite_avant_le_brvm_30(db: Database) -> None:
    _remplir(db, "TSTA")
    noter_et_stocker(db, JOURS[-1])
    db["indices_daily"].delete_many({"ticker": "BRVM30", "date": {"$lt": JOURS[-200]}})
    noter_et_stocker(db, JOURS[-2])
    indices = {d["date"]: d["indice_beta"] for d in db["risk_scores"].find()}
    assert indices == {JOURS[-1]: "BRVM30", JOURS[-2]: "BRVMC"}


def test_titre_introduit_depuis_peu(db: Database) -> None:
    _remplir(db, "TSTA")
    db["ohlcv_daily"].insert_many(_serie("NEUF", JOURS[-30:]))
    db["instruments"].insert_one({"ticker": "NEUF"})
    evaluer_et_stocker(db, JOURS[-1])
    note = noter_et_stocker(db, JOURS[-1]).loc["NEUF"]
    # Ses absences d'avant l'introduction ne comptent pas, mais seule la liquidité est connue.
    assert note["frequence_cotation"] == 1 and pd.isna(note["volatilite"])
    assert note["safety_score"] == round(note["liquidite"], 1)
    assert note["lecture_incomplete"]


def test_recalcul_de_toutes_les_seances(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    _remplir(db, "TSTA", "TSTB")
    ancienne = {"safety_score": 1.0, "metrique_retiree": 1.0}
    db["risk_scores"].insert_many(
        [{"ticker": t, "date": j, **ancienne} for t in ("TSTA", "RADIE") for j in JOURS[-2:]]
    )
    monkeypatch.setattr(safety, "MONGO_DB", NOM_BASE)
    assert safety.main(["--tout"]) == 0
    notes = list(db["risk_scores"].find())
    assert {(n["ticker"], n["date"]) for n in notes} == {
        (t, j) for t in ("TSTA", "TSTB") for j in JOURS[-2:]
    }
    # La fiabilité des données est refaite avant le score, et les anciens champs disparaissent.
    assert all(n["fiabilite"] is not None and "metrique_retiree" not in n for n in notes)


def test_bruit_de_calcul_sans_effet_sur_la_date(db: Database) -> None:
    jour = datetime(2026, 1, 1)
    notes = pd.DataFrame(
        {"beta": [0.7322202199344321, 2 / 3], "safety_score": [62.0, 71.5]}, index=["TSTA", "TSTB"]
    )
    store_scores(db, notes, jour)
    db["risk_scores"].update_many({}, {"$set": {"updated_at": jour}})
    store_scores(db, notes * (1 + 1e-15), jour)
    assert db["risk_scores"].distinct("updated_at") == [jour]


def test_dernier_dividende_paye_confirme_ou_non(db: Database) -> None:
    def fiche(ticker: str, annee: int, origine: str, confirme: bool | None) -> dict:
        return {
            "ticker": ticker,
            "exercice": annee - 1,
            "date_paiement": datetime(annee, 6, 30),
            "origine_montant": origine,
            "confirme": confirme,
        }

    db["dividends"].insert_many(
        [
            fiche("AVIS", 2026, "avis", None),
            fiche("RETROUVE", 2026, "calendrier", True),
            fiche("CALENDRIER", 2025, "avis", True),
            fiche("CALENDRIER", 2026, "calendrier", None),
            fiche("DESACCORD", 2026, "calendrier", False),
            fiche("FUTUR", 2026, "boc", None),
            fiche("FUTUR", 2027, "calendrier", None),
        ]
    )
    assert dividendes_non_confirmes(db, datetime(2026, 12, 24)) == {"CALENDRIER", "DESACCORD"}
    # Avant le paiement, le dividende ne compte pas encore.
    assert dividendes_non_confirmes(db, datetime(2025, 12, 24)) == set()


@pytest.mark.parametrize("tout", [True, False])
def test_indicateurs_d_une_barre_ecartee_supprimes(db: Database, tout: bool) -> None:
    jours = [j.to_pydatetime() for j in pd.bdate_range(end="2026-12-24", periods=60)]
    barres = [
        {
            "ticker": t,
            "date": j,
            **dict.fromkeys(("high", "low", "close"), 100.0 + i % 7),
            "volume": 10.0,
        }
        for t in ("TSTA", "TSTB")
        for i, j in enumerate(jours)
    ]
    db["ohlcv_daily"].insert_many(barres)
    calculer_et_stocker(db)
    ecartees = {"ticker": "TSTA", "date": {"$in": [jours[3], jours[-1]]}}
    db["ohlcv_daily"].delete_many(ecartees)

    # Jusqu'à l'avant-dernière séance, la ligne du dernier jour n'est pas jugée.
    calculer_et_stocker(db, jours[-2], tout)
    assert db["indicators"].distinct("date", ecartees) == [jours[-1]]
    calculer_et_stocker(db, tout=tout)
    assert db["indicators"].count_documents(ecartees) == 0
    assert db["indicators"].count_documents({}) == 2 * len(jours) - 2
