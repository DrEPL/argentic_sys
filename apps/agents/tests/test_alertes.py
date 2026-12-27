"""Tests des alertes internes (les tests de la boîte d'envoi nécessitent MongoDB)."""

from __future__ import annotations

import smtplib
from collections.abc import Iterator
from datetime import datetime
from email.message import EmailMessage

import pytest
from pymongo import MongoClient
from pymongo.collection import Collection
from pymongo.errors import PyMongoError

from brvm_agents import alertes, fiabilite
from brvm_agents.config import MONGO_URI


@pytest.fixture
def boite() -> Iterator[Collection]:
    client: MongoClient = MongoClient(MONGO_URI, serverSelectionTimeoutMS=1500)
    try:
        client.admin.command("ping")
    except PyMongoError:
        pytest.skip("MongoDB non disponible")
    nom = "brvm_test_alertes"
    client.drop_database(nom)
    yield client[nom][alertes.COLLECTION]
    client.drop_database(nom)
    client.close()


class FauxSMTP:
    """Remplace smtplib.SMTP et garde les emails reçus."""

    recus: list[EmailMessage] = []
    refuse = False

    def __init__(self, *args: object, **options: object) -> None:
        self.chiffre = False

    def __enter__(self) -> FauxSMTP:
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def starttls(self, context: object) -> None:
        self.chiffre = True

    def login(self, user: str, mot_de_passe: str) -> None:
        assert self.chiffre, "le mot de passe ne doit jamais partir en clair"
        if self.refuse:
            raise smtplib.SMTPAuthenticationError(535, b"refus")

    def send_message(self, email: EmailMessage) -> None:
        self.recus.append(email)


@pytest.fixture
def smtp(monkeypatch: pytest.MonkeyPatch) -> type[FauxSMTP]:
    monkeypatch.setattr(FauxSMTP, "recus", [])
    monkeypatch.setattr(alertes.smtplib, "SMTP", FauxSMTP)
    monkeypatch.setattr(alertes, "SMTP_USER", "batch@example.test")
    monkeypatch.setattr(alertes, "SMTP_PASSWORD", "secret-de-test")
    monkeypatch.setattr(alertes, "ALERTES_DESTINATAIRE", "equipe@example.test")
    return FauxSMTP


def test_alertes_groupees_et_envoyees_une_seule_fois(
    boite: Collection, smtp: type[FauxSMTP]
) -> None:
    for _ in range(2):
        alertes.deposer(boite, "2026-07-17", "site en panne", "panne:1")
    alertes.deposer(boite, "2026-07-16", "étape fiabilite : panne")

    assert alertes.envoyer_en_attente(boite) == 2
    assert alertes.envoyer_en_attente(boite) == 0
    (email,) = smtp.recus
    assert email["To"] == "equipe@example.test" and "2 alertes" in email["Subject"]
    assert email.get_content().splitlines() == [
        "- 17/07/2026 : site en panne",
        "- 16/07/2026 : étape fiabilite : panne",
    ]


def test_echec_d_envoi_repris_au_passage_suivant(
    boite: Collection,
    smtp: type[FauxSMTP],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    alertes.deposer(boite, "2026-07-17", "échec")
    monkeypatch.setattr(smtp, "refuse", True)
    assert alertes.envoyer_en_attente(boite) == 0
    assert "secret-de-test" not in caplog.text

    monkeypatch.setattr(smtp, "refuse", False)
    assert alertes.envoyer_en_attente(boite) == 1


def test_sans_identifiants_les_alertes_attendent(
    boite: Collection, smtp: type[FauxSMTP], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(alertes, "SMTP_PASSWORD", "")
    alertes.deposer(boite, "2026-07-17", "échec")
    assert alertes.envoyer_en_attente(boite) == 0
    assert smtp.recus == [] and boite.count_documents({"envoyee": None}) == 1


def test_retirer_garde_les_alertes_envoyees(boite: Collection, smtp: type[FauxSMTP]) -> None:
    alertes.deposer(boite, "2026-07-16", "panne", "panne:16")
    alertes.envoyer_en_attente(boite)
    alertes.deposer(boite, "2026-07-17", "panne", "panne:17")
    alertes.deposer(boite, "2026-07-17", "échec", "echec:17")
    alertes.retirer(boite, "panne:")
    assert {d["_id"] for d in boite.find()} == {"panne:16", "echec:17"}


def test_titre_devenu_fragile(boite: Collection) -> None:
    db = boite.database
    seances = [datetime(2026, 7, j) for j in (13, 14, 15, 16, 17)]
    db["indices_daily"].insert_many([{"ticker": "BRVMC", "date": s} for s in seances])
    db["ohlcv_daily"].insert_many(
        [{"ticker": t, "date": s, "close": 100, "volume": 0} for s in seances for t in "AB"]
    )
    # A était fiable, B était déjà fragile ; le journal seul (sans score) ne compte pas.
    db["data_quality"].insert_many(
        [
            {"ticker": "A", "date": seances[2], "score": 80, "fragile": False},
            {"ticker": "A", "date": seances[3], "journal": []},
            {"ticker": "B", "date": seances[2], "score": 40, "fragile": True},
        ]
    )
    bilan = fiabilite.evaluer_et_stocker(db, seances[4])
    assert bilan["fragiles"] == ["A", "B"] and bilan["devenus_fragiles"] == ["A"]
