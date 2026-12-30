"""Tests des fondamentaux (ceux qui lisent la base nécessitent MongoDB)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime

import pytest
from pymongo import MongoClient
from pymongo.database import Database

from brvm_scraper import config
from brvm_scraper.fondamentaux import (
    AGE_PER_MAX,
    completer_reference,
    ecart_capitalisation,
    lire_comptes,
    lire_titres,
    ranger_fondamentaux,
)
from brvm_scraper.registre import RegistreError

from .test_storage import needs_mongo

SEANCE = datetime(2026, 12, 24)


def _societe(
    resultats: dict[int, float | None],
    bnpa: dict[int, float | None],
    nb_titres: float | None = 1_000_000.0,
    flottant: float | None = 20.0,
) -> dict:
    return {
        "annees_disponibles": sorted(resultats),
        "date_source": "2026-12-28",
        "flottant": flottant,
        "nb_titres": nb_titres,
        "series": {
            "resultat_net": {str(a): v for a, v in resultats.items()},
            "bnpa": {str(a): v for a, v in bnpa.items()},
            "ebitda": {},
            "roe": {str(a): 12.5 for a in resultats},
        },
    }


def _blob(**societes: dict) -> bytes:
    return json.dumps({"_meta": {"schema_version": 3}, **societes}).encode()


def test_lire_comptes() -> None:
    comptes = lire_comptes(_blob(SIBC=_societe({2025: 500, 2024: 400, 2023: None}, {2025: 500})))
    ancienne, derniere = comptes["SIBC"]  # l'exercice sans résultat net est ignoré
    assert (ancienne["exercice"], ancienne["bnpa"]) == (2024, None)
    assert (derniere["exercice"], derniere["resultat_net"], derniere["ebitda"]) == (2025, 500, None)
    assert "roe" not in derniere  # les ratios se recalculent
    assert derniere["releve_le"] == datetime(2026, 12, 28)


def test_lire_titres() -> None:
    sans_rien = _societe({2025: 1}, {}, nb_titres=None, flottant=None)
    boam = _societe({2025: 1}, {}, 27_450_000, 21.44)
    blob = _blob(SNTS=_societe({2025: 1}, {}, 1e8, 22.47), BOAM=boam, BBGC=sans_rien, T=sans_rien)
    fiches = [
        {"ticker": "SNTS", "flottant_fiche_pct": 23.2, "fiche_date": datetime(2019, 12, 31)},
        {"ticker": "BOAM", "flottant_fiche_pct": 35.82, "fiche_date": datetime(2025, 12, 31)},
        {"ticker": "BBGC"},
    ]
    assert lire_titres(blob, fiches) == {
        # Nombre de titres d'avant le fractionnement dans le dépôt public, fiche trop ancienne.
        "SNTS": {
            "nombre_actions": 1_000_000_000,
            "flottant_pct": 22.47,
            "flottant_source": "depot_public",
        },
        "BOAM": {
            "nombre_actions": 27_450_000,
            "flottant_pct": 35.82,
            "flottant_source": "fiche_brvm",
        },
        "BBGC": {"nombre_actions": 50_000_000, "flottant_pct": 20.0, "flottant_source": "avis"},
        "T": {},
    }


@pytest.mark.parametrize(
    ("bnpa", "per_boc", "attendu", "origine", "confirme"),
    [
        (500, 16.0, 500, "publie", True),  # 8 000 / 16 = 500
        (260, 16.0, 500, "calcule", True),  # ETI : le BOC donne raison au calcul
        (260, None, 260, "publie", None),  # désaccord, mais rien pour trancher
        (None, None, 500, "calcule", None),
        (500, 10.0, 500, "publie", False),  # 800 : la BRVM retient les comptes IFRS
    ],
)
def test_bnpa_de_reference(
    bnpa: float | None, per_boc: float | None, attendu: float, origine: str, confirme: bool | None
) -> None:
    (fiche,) = lire_comptes(_blob(T=_societe({2025: 500}, {2025: bnpa})))["T"]
    cours, boc = {"close": 9000.0, "date": SEANCE}, {"cours_reference": 8000.0, "per": per_boc}
    completer_reference(fiche, 1_000_000, cours, boc)
    assert (fiche["bnpa"], fiche["origine_bnpa"], fiche["confirme"]) == (attendu, origine, confirme)
    assert fiche["bnpa_coherent"] is (attendu == 500)
    assert (fiche["per"], fiche["per_boc"]) == (round(9000 / attendu, 2), per_boc)


def test_perte_sans_per() -> None:
    (fiche,) = lire_comptes(_blob(T=_societe({2025: -30}, {2025: None})))["T"]
    completer_reference(fiche, 1_000_000, {"close": 900.0, "date": SEANCE}, None)
    assert (fiche["bnpa"], fiche["per"], fiche["confirme"]) == (-30, None, None)


@pytest.fixture
def db() -> Iterator[Database]:
    client: MongoClient = MongoClient(config.MONGO_URI)
    nom = "brvm_test_fondamentaux"
    client.drop_database(nom)
    yield client[nom]
    client.drop_database(nom)
    client.close()


@needs_mongo
def test_ranger_fondamentaux(db: Database) -> None:
    db["instruments"].insert_many([{"ticker": "SIBC", "nom": "SIB"}, {"ticker": "BBGC"}])
    db["ohlcv_daily"].insert_one({"ticker": "SIBC", "date": SEANCE, "close": 8000.0})
    bbgc = _societe({2025: 27197}, {2025: 544}, nb_titres=None, flottant=None)
    premier = _blob(SIBC=_societe({2024: 400, 2025: 500}, {2024: 400, 2025: 500}), BBGC=bbgc)
    db["market_data"].insert_many(
        [
            {"ticker": "SIBC", "date": SEANCE, "cours_reference": 8000.0, "per": 16.0},
            # Titre suspendu : son dernier PER est trop ancien pour servir de contrôle.
            {
                "ticker": "BBGC",
                "date": SEANCE - 2 * AGE_PER_MAX,
                "cours_reference": 9.0,
                "per": 9.0,
            },
        ]
    )
    bilan = ranger_fondamentaux(db, premier)
    assert (bilan["titres"], bilan["fiches"], bilan["sans_flottant"]) == (2, 3, [])
    assert (bilan["confirmes"], bilan["en_desaccord"]) == (1, [])
    sans = {"_id": 0, "created_at": 0, "updated_at": 0}
    sib = db["instruments"].find_one({"ticker": "SIBC"}, sans)
    assert sib == {
        "ticker": "SIBC",
        "nom": "SIB",
        "nombre_actions": 1_000_000,
        "flottant_pct": 20.0,
        "flottant_source": "depot_public",
    }

    # Un an plus tard, la source ne montre plus 2024 : il reste, et 2026 devient la référence.
    second = _blob(SIBC=_societe({2025: 510, 2026: 600}, {2025: 510, 2026: 600}), BBGC=bbgc)
    ranger_fondamentaux(db, second)
    fiches = list(db["fundamentals"].find({"ticker": "SIBC"}, sort=[("exercice", 1)]))
    assert [(f["exercice"], f["bnpa"], f["reference"]) for f in fiches] == [
        (2024, 400, False),
        (2025, 510, False),
        (2026, 600, True),
    ]
    assert fiches[-1]["per"] == 13.33 and "per" not in fiches[1]

    with pytest.raises(RegistreError, match="incomplet"):
        ranger_fondamentaux(db, _blob(BBGC=bbgc))


@needs_mongo
def test_ecart_de_capitalisation(db: Database) -> None:
    cours = {"SAFC": 2900.0, "SIBC": 8000.0, "SEMC": 50.0}
    publiee = 2900.0 * 1000 + 8000.0 * 100 + 50.0 * 10
    db["instruments"].insert_many([{"ticker": t} for t in ("SAFC", "SIBC", "SEMC")])
    assert ecart_capitalisation(db, publiee, cours, SEANCE) is None  # rien à comparer

    def _nombre(ticker: str, nombre: int) -> None:
        db["instruments"].update_one({"ticker": ticker}, {"$set": {"nombre_actions": nombre}})

    _nombre("SIBC", 100)
    _nombre("SAFC", 1000)
    message = ecart_capitalisation(db, publiee, cours, SEANCE)
    assert message == "nombre de titres inconnu : SEMC"

    _nombre("SEMC", 10)
    assert ecart_capitalisation(db, publiee, cours, SEANCE) is None

    _nombre("SAFC", 600)
    message = ecart_capitalisation(db, publiee, cours, SEANCE)
    assert message is not None and message.startswith("écart de +1 160 000 FCFA")
    assert "nombre de titres à revoir" in message
    db["corporate_events"].insert_one(
        {"ticker": "SAFC", "famille": "capital", "published_at": datetime(2026, 12, 1)}
    )
    message = ecart_capitalisation(db, publiee, cours, SEANCE)
    assert message is not None and message.endswith("explicable par +400 titres pour SAFC")
