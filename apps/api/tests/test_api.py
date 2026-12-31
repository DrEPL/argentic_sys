"""Tests de l'API (TestClient in-process), sur une base MongoDB temporaire remplie ici."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from brvm_api.config import MONGO_URI
from brvm_api.db import get_db
from brvm_api.main import app

VEILLE, SEANCE, LENDEMAIN = (datetime(2026, 7, jour) for jour in (15, 16, 17))
COURS = {  # veille, séance
    "SNTS": (100.0, 105.0),
    "NTLC": (200.0, 190.0),
    "ETIT": (20.0, 20.0),
    "LNBB": (50.0, 50.0),
}
SCORES = {"SNTS": (80.0, 95.0), "NTLC": (55.0, 90.0), "LNBB": (90.0, 40.0)}  # note, fiabilité
COMPTES = {
    "exercice": 2025,
    "couverture": 60.0,
    "criteres": {
        "prix": {"valeur": None, "mediane": 12.5, "groupe": "SERVICES FINANCIERS", "points": 0.0}
    },
}

PDF = "https://www.brvm.org/avis.pdf"

client = TestClient(app)


def _barre(ticker: str, jour: datetime, cours: float) -> dict:
    prix = dict.fromkeys(("open", "high", "low", "close"), cours)
    return {"ticker": ticker, "date": jour, "volume": 10, **prix}


def _remplir(db: Database) -> None:
    db["exchange_rates"].insert_one({"devise": "USD", "date": SEANCE, "fcfa": 600.0})
    db["instruments"].insert_many([{"ticker": t, "nom": f"Société {t}"} for t in COURS])
    suspension = {"statut": "suspendu", "depuis": SEANCE, "avis": "270-2026", "document": "a.pdf"}
    db["instruments"].update_one({"ticker": "ETIT"}, {"$set": {"statuts": [suspension]}})
    partage = {"date": SEANCE, "nature": "fractionnement", "facteur": 0.1, "titres": 10}
    db["instruments"].update_one({"ticker": "SNTS"}, {"$set": {"operations": [partage]}})
    radiation = {"statut": "radie", "depuis": SEANCE}
    db["instruments"].insert_one({"ticker": "SVOC", "statuts": [radiation]})
    db["indices_daily"].insert_one(_barre("BRVMAG", datetime(2025, 12, 31), 340.0))
    db["data_status"].insert_many(
        [
            {
                "_id": "indices",
                "statut": "incomplet",
                "donnees_au": SEANCE,
                "mis_a_jour": datetime(2026, 7, 16, 17, 5),
                "presents": 10,
                "attendus": 11,
                "manquants": ["BRVM-EN"],
            },
            {
                "_id": "avis",
                "statut": "en_retard",
                "donnees_au": None,
                "mis_a_jour": None,
                "presents": None,
                "attendus": None,
                "manquants": [],
            },
        ]
    )
    for rang, jour in enumerate((VEILLE, SEANCE)):
        db["ohlcv_daily"].insert_many([_barre(t, jour, c[rang]) for t, c in COURS.items()])
        db["indices_daily"].insert_one(_barre("BRVMC", jour, 480.0 + rang))
        db["risk_scores"].insert_many(
            [
                {
                    "ticker": t,
                    "date": jour,
                    "safety_score": note,
                    "fiabilite": fiabilite,
                    "lecture_incomplete": fiabilite < 45,
                    "beta": 0.9,
                    "indice_beta": "BRVM30",
                    "note_comptes": 62.0,
                    "comptes": COMPTES,
                }
                for t, (note, fiabilite) in SCORES.items()
            ]
        )
    db["market_data"].insert_many(
        [
            {"ticker": t, "date": SEANCE, "cloture": fin, "variation_jour_pct": (fin / debut - 1)}
            for t, (debut, fin) in COURS.items()
        ]
    )
    db["bonds"].insert_many(
        [
            {
                "code": "TPCI.O1",
                "titre": "Trésor ivoirien",
                "type": "souveraine",
                "emetteur": "Côte d'Ivoire",
                "date": SEANCE,
                "echeance": datetime(2029, 3, 31),
                "rendement_pct": 6.1,
            },
            {"code": "SNTS.O1", "titre": "Sonatel", "type": "entreprise", "date": SEANCE},
            {
                "code": "FSNTS.O1",
                "titre": "Fonds",
                "type": "fctc",
                "emetteur": "FSNTS",
                "date": SEANCE,
            },
        ]
    )
    commun = {"date": SEANCE, "seances_suivies": 14, "seances_echangees": 1}
    agences = [{"agence": "GCR", "echelle": "régionale", "long_terme": "AA", "date": VEILLE}]
    detail = {"niveau": "BB-", "origine": "obligation", "agences": agences, "vie_moyenne": 2.5}
    db["bond_scores"].insert_many(
        [
            {"code": "TPCI.O1", "note": None, "motif": "sans_note_agence", **commun},
            {"code": "SNTS.O1", "note": 90.0, "note_ancienne": True, **commun},
            {"code": "FSNTS.O1", "note": 60.0, "note_ancienne": False, **commun, **detail},
        ]
    )
    # Cours arrivés pendant le batch, avant les notes de la séance.
    db["bonds"].insert_one({"code": "TPCI.O1", "titre": "Trésor ivoirien", "date": LENDEMAIN})
    db["indicators"].insert_many(
        [
            {"ticker": "SNTS", "date": VEILLE, "rsi14": 48.123456, "atr14": None},
            {"ticker": "SNTS", "date": SEANCE, "rsi14": 55.0, "atr14": 2.5},
        ]
    )
    prevision = {
        "ticker": "SNTS",
        "date": SEANCE,
        "volatilite": 0.2,
        "volatilite_historique": 0.25,
        "methode": "garch",
        "prix_5": 95.0,
        "prix_50": 105.0,
        "prix_95": 116.0,
    }
    db["predictions"].insert_many([{**prevision, "horizon": h} for h in (20, 5)])
    # Vendredi d'avant, puis réglage fait à la séance même pour la semaine suivante.
    db["calibrations"].insert_many(
        [
            {"date": j, "horizon": 5, "previsions": 1800, "dedans": d, "sous": 0.06, "sur": 0.07}
            for j, d in ((datetime(2026, 7, 10), 0.87), (SEANCE, 0.5))
        ]
    )
    db["fundamentals"].insert_many(
        [
            {"ticker": "SNTS", "exercice": 2024, "ca": 900, "resultat_net": 90},
            {
                "ticker": "SNTS",
                "exercice": 2025,
                "ca": 1000,
                "resultat_net": 100,
                "per": 10.5,
                "date_cours": SEANCE,
            },
        ]
    )
    calendrier = {"devise": "FCFA", "origine_montant": "calendrier", "facteur_ajustement": 1}
    db["dividends"].insert_many(
        [
            {
                **calendrier,
                "ticker": "SNTS",
                "exercice": 2025,
                "net": 50.0,
                "date_detachement": SEANCE,
                "date_paiement": datetime(2026, 7, 20),
                "facteur_ajustement": 0.1,
                "document": PDF,
            },
            {
                **calendrier,
                "ticker": "NTLC",
                "exercice": 2025,
                "net": None,
                "montant_non_verifie": 12.0,
                "date_paiement": VEILLE,
            },
        ]
    )
    avis = {"annee": 2026, "document": PDF}
    ag = {"famille": "assemblee", "categorie": "ag_meeting", "titre": "Assemblée"}
    db["corporate_events"].insert_many(
        [
            {
                **avis,
                **ag,
                "_id": "a",
                "ticker": "SNTS",
                "published_at": VEILLE,
                "date_effet": datetime(2026, 8, 3),
            },
            {
                **avis,
                "_id": "b",
                "ticker": None,
                "famille": "marche",
                "categorie": "market_closed",
                "titre": "Jour férié",
                "published_at": SEANCE,
            },
            {**avis, **ag, "_id": "c", "ticker": "NTLC", "published_at": None},
        ]
    )
    notes = [
        ("Côte d'Ivoire", "Fitch", "BB-", VEILLE),
        ("Côte d'Ivoire", "Fitch", "BB", SEANCE),
        ("Côte d'Ivoire", "Moody's", "Ba2", VEILLE),
        ("SNTS", "GCR", "AAA", SEANCE),
        ("FSNTS.O1", "GCR", "AA", SEANCE),
    ]
    db["notations"].insert_many(
        [
            {
                "emetteur": emetteur,
                "agence": agence,
                "echelle": None,
                "long_terme": note,
                "date": jour,
                "source": "a.pdf",
            }
            for emetteur, agence, note, jour in notes
        ]
    )


@pytest.fixture(scope="module", autouse=True)
def base() -> Iterator[None]:
    mongo: MongoClient = MongoClient(MONGO_URI, serverSelectionTimeoutMS=1500)
    nom = "brvm_test_api"
    try:
        mongo.drop_database(nom)
    except PyMongoError:
        pytest.skip("MongoDB non disponible")
    _remplir(mongo[nom])
    app.dependency_overrides[get_db] = lambda: mongo[nom]
    yield
    app.dependency_overrides.clear()
    mongo.drop_database(nom)
    mongo.close()


def test_health() -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_list_stocks_classes_par_score() -> None:
    resp = client.get("/stocks")
    assert resp.status_code == 200
    # Du plus sûr au plus risqué, puis les lectures incomplètes et les titres sans score.
    champs = ("ticker", "safety_score", "fiabilite", "lecture_incomplete")
    assert [tuple(s[c] for c in champs) for s in resp.json()] == [
        ("SNTS", 80.0, 95.0, False),
        ("NTLC", 55.0, 90.0, False),
        ("LNBB", 90.0, 40.0, True),
        ("ETIT", None, None, None),
    ]


def test_statut_de_cotation() -> None:
    statuts = {s["ticker"]: (s["statut"], s["statut_depuis"]) for s in client.get("/stocks").json()}
    assert statuts["SNTS"] == ("cote", None)
    assert statuts["ETIT"] == ("suspendu", "2026-07-16")
    assert "SVOC" not in statuts  # radié

    # La veille, ETIT cotait encore et SVOC n'était pas radié.
    veille = client.get("/stocks", params={"date": "2026-07-15"}).json()
    assert {s["ticker"]: s["statut"] for s in veille} == dict.fromkeys([*COURS, "SVOC"], "cote")

    detail = client.get("/stocks/ETIT").json()
    assert detail["statut"] == "suspendu"
    assert [(s["depuis"], s["avis"]) for s in detail["statuts"]] == [("2026-07-16", "270-2026")]


def test_stock_detail() -> None:
    resp = client.get("/stocks/SNTS")
    assert resp.status_code == 200
    detail = resp.json()
    assert detail["ticker"] == "SNTS"
    assert (detail["safety_score"], detail["fiabilite"]) == (80.0, 95.0)
    assert detail["date_score"] == "2026-07-16"
    assert detail["metrics"] == {"beta": 0.9, "indice_beta": "BRVM30"}
    assert (detail["note_comptes"], detail["comptes"]) == (62.0, COMPTES)
    assert [b["close"] for b in detail["history"]] == [100.0, 105.0]
    # Aucun cours du dollar n'est connu avant la séance.
    assert [b["close_usd"] for b in detail["history"]] == [None, 0.175]
    assert client.get("/stocks/SNTS/history").json() == detail["history"]
    assert [(o["date"], o["facteur"]) for o in detail["operations"]] == [("2026-07-16", 0.1)]
    assert [n["long_terme"] for n in detail["notations"]] == ["AAA"]


def test_stock_inconnu_404() -> None:
    assert client.get("/stocks/ZZZZ").status_code == 404


def test_titre_inconnu_ou_sans_donnee() -> None:
    for route in (
        "/stocks/ZZZZ/indicators",
        "/stocks/ZZZZ/predictions",
        "/stocks/ZZZZ/fundamentals",
        "/dividends?ticker=ZZZZ",
        "/notices?ticker=ZZZZ",
    ):
        assert client.get(route).status_code == 404, route
    # Titre connu : une liste vide veut dire « aucune donnée ».
    assert client.get("/dividends?ticker=etit").json() == []


def test_indicateurs() -> None:
    points = client.get("/stocks/snts/indicators").json()
    assert [(p["date"], p["rsi14"], p["atr14"]) for p in points] == [
        ("2026-07-15", 48.1235, None),
        ("2026-07-16", 55.0, 2.5),
    ]
    dernier = client.get("/stocks/SNTS/indicators", params={"days": 1}).json()
    assert [p["date"] for p in dernier] == ["2026-07-16"]


def test_previsions() -> None:
    resp = client.get("/stocks/SNTS/predictions")
    assert resp.status_code == 200
    assert resp.json()["date"] == "2026-07-16"
    cinq, vingt = resp.json()["previsions"]
    assert (cinq["horizon"], cinq["prix_5"], cinq["prix_95"]) == (5, 95.0, 116.0)
    # La justesse est celle des bornes utilisées, réglées la semaine d'avant.
    assert (cinq["justesse"]["date"], cinq["justesse"]["dedans"]) == ("2026-07-10", 0.87)
    assert (vingt["horizon"], vingt["justesse"]) == (20, None)
    assert client.get("/stocks/ETIT/predictions").status_code == 404  # suspendu
    assert client.get("/stocks/SNTS/predictions?date=2026-07-15").status_code == 404


def test_fondamentaux() -> None:
    dernier, ancien = client.get("/stocks/SNTS/fundamentals").json()
    assert (dernier["exercice"], dernier["per"], dernier["date_cours"]) == (
        2025,
        10.5,
        "2026-07-16",
    )
    assert (ancien["exercice"], ancien["resultat_net"], ancien["per"]) == (2024, 90, None)


def test_dividendes() -> None:
    snts, ntlc = client.get("/dividends").json()
    assert (snts["ticker"], snts["nom"], snts["document"]) == ("SNTS", "Société SNTS", PDF)
    # Le cours de la veille (100) est déjà divisé par 10 : il valait 1 000 quand 50 F ont été payés.
    assert (snts["net"], snts["net_ajuste"], snts["rendement_pct"]) == (50.0, 5.0, 5.0)
    # Montant dont on ne sait pas s'il est brut ou net : pas de rendement.
    assert (ntlc["montant_non_verifie"], ntlc["net_ajuste"], ntlc["rendement_pct"]) == (
        12.0,
        None,
        None,
    )
    a_venir = client.get("/dividends", params={"debut": "2026-07-16"}).json()
    assert [d["ticker"] for d in a_venir] == ["SNTS"]


def test_avis() -> None:
    def titres(**filtre: str | int) -> list[str | None]:
        resp = client.get("/notices", params=filtre)
        assert resp.status_code == 200
        return [a["ticker"] for a in resp.json()]

    # Du plus récent au plus ancien, puis les avis sans date de publication.
    assert titres() == [None, "SNTS", "NTLC"]
    assert titres(limit=1) == [None]
    assert titres(ticker="snts") == ["SNTS"]
    assert titres(famille="marche") == [None]
    # L'assemblée du 3 août a été annoncée le 15 juillet.
    assert titres(debut="2026-08-01", fin="2026-08-31") == ["SNTS"]
    assert client.get("/notices", params={"famille": "inconnue"}).status_code == 422


def test_bonds() -> None:
    resp = client.get("/bonds")
    assert resp.status_code == 200
    # Note d'agence récente, puis ancienne, puis obligation sans note. Le 17, les notes manquent.
    assert [(b["code"], b["date"], b["note"], b["motif"]) for b in resp.json()] == [
        ("FSNTS.O1", "2026-07-16", 60.0, None),
        ("SNTS.O1", "2026-07-16", 90.0, None),
        ("TPCI.O1", "2026-07-16", None, "sans_note_agence"),
    ]


def test_indices() -> None:
    resp = client.get("/indices")
    assert resp.status_code == 200
    assert [(i["code"], i["close"]) for i in resp.json()] == [
        ("BRVMAG", 340.0),
        ("BRVMC", 481.0),
    ]


def test_stock_scores() -> None:
    resp = client.get("/stocks/SNTS/scores")
    assert resp.status_code == 200
    assert [(p["date"], p["fiabilite"]) for p in resp.json()] == [
        ("2026-07-15", 95.0),
        ("2026-07-16", 95.0),
    ]


def test_bond_detail() -> None:
    resp = client.get("/bonds/tpci.o1")
    assert resp.status_code == 200
    fiche = resp.json()
    assert fiche["code"] == "TPCI.O1" and fiche["date"] == "2026-07-16"
    assert fiche["echeance"] == "2029-03-31" and fiche["rendement_pct"] == 6.1
    # Seule la dernière note de chaque agence est donnée.
    assert [(n["agence"], n["long_terme"]) for n in fiche["notations"]] == [
        ("Fitch", "BB"),
        ("Moody's", "Ba2"),
    ]
    # Un fonds a sa propre note, rangée sous le code de l'obligation.
    fonds = client.get("/bonds/fsnts.o1").json()
    assert [n["long_terme"] for n in fonds["notations"]] == ["AA"]
    assert (fonds["note"], fonds["niveau"], fonds["origine"]) == (60.0, "BB-", "obligation")
    assert [(a["agence"], a["date"]) for a in fonds["agences"]] == [("GCR", "2026-07-15")]


def test_bonds_filtre_type() -> None:
    resp = client.get("/bonds", params={"type": "souveraine"})
    assert resp.status_code == 200
    assert [b["code"] for b in resp.json()] == ["TPCI.O1"]


def test_index_history() -> None:
    resp = client.get("/indices/BRVMC/history", params={"days": 30})
    assert resp.status_code == 200
    assert len(resp.json()) == 2


def test_data_status() -> None:
    avis, indices = client.get("/data-status").json()
    assert (avis["jeu"], avis["statut"], avis["donnees_au"]) == ("avis", "en_retard", None)
    assert (indices["donnees_au"], indices["presents"], indices["attendus"]) == (
        "2026-07-16",
        10,
        11,
    )
    assert indices["manquants"] == ["BRVM-EN"]


def test_market() -> None:
    resp = client.get("/market")
    assert resp.status_code == 200
    data = resp.json()
    assert data["date"] == "2026-07-16"
    assert [i["code"] for i in data["indices"]] == ["BRVMC"]  # BRVMAG est arrêté depuis 2025
    assert data["dollar"] == {"date": "2026-07-16", "fcfa": 600.0}
    assert data["hausses"][0]["ticker"] == "SNTS" and data["baisses"][0]["ticker"] == "NTLC"
