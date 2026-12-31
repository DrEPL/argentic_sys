"""Tests des comptes et de la connexion, sur une base MongoDB temporaire."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from httpx import Response
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from brvm_api import auth, config
from brvm_api.db import creer_index, get_db
from brvm_api.main import app

EMAIL, MOT_DE_PASSE = "awa@example.com", "un baobab au soleil"
CLE = "cle-de-test-" * 4


@pytest.fixture(scope="module")
def mongo() -> Iterator[Database]:
    client: MongoClient = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=1500)
    nom = "brvm_test_auth"
    try:
        client.drop_database(nom)
    except PyMongoError:
        pytest.skip("MongoDB non disponible")
    creer_index(client[nom])
    yield client[nom]
    client.drop_database(nom)
    client.close()


@pytest.fixture
def db(mongo: Database, monkeypatch: pytest.MonkeyPatch) -> Iterator[Database]:
    """Base avec un seul compte, celui d'Awa."""
    monkeypatch.setattr(config, "JWT_SECRET", CLE)
    monkeypatch.setattr(auth, "COUT_BCRYPT", 4)  # le minimum, pour des tests rapides
    for collection in ("users", "sessions", "login_failures"):
        mongo[collection].delete_many({})
    app.dependency_overrides[get_db] = lambda: mongo
    assert _inscrire(_navigateur(), EMAIL).status_code == 201
    yield mongo
    app.dependency_overrides.pop(get_db)


def _navigateur() -> TestClient:
    """Client avec ses propres cookies, en https : le cookie de session l'exige."""
    return TestClient(app, base_url="https://testserver")


def _inscrire(client: TestClient, email: str, mot_de_passe: str = MOT_DE_PASSE) -> Response:
    return client.post("/auth/register", json={"email": email, "mot_de_passe": mot_de_passe})


def _connecter(client: TestClient, email: str = EMAIL, mdp: str = MOT_DE_PASSE) -> Response:
    return client.post("/auth/login", data={"username": email, "password": mdp})


def _moi(client: TestClient, jeton: str) -> Response:
    return client.get("/auth/me", headers={"Authorization": f"Bearer {jeton}"})


def test_inscription(db: Database) -> None:
    client = _navigateur()
    compte = _inscrire(client, "Kofi@Example.com").json()
    assert compte["email"] == "kofi@example.com" and "mot_de_passe" not in compte
    assert _inscrire(client, "KOFI@example.com").status_code == 409
    range_ = db["users"].find_one({"_id": compte["user_id"]})
    assert range_ is not None and range_["mot_de_passe"].startswith(b"$2b$")


@pytest.mark.parametrize(
    ("email", "mot_de_passe"),
    [("pas un email", MOT_DE_PASSE), ("a@example.com", "court"), ("a@example.com", "é" * 37)],
)
def test_inscription_refusee(db: Database, email: str, mot_de_passe: str) -> None:
    reponse = _inscrire(_navigateur(), email, mot_de_passe)
    assert reponse.status_code == 422
    assert mot_de_passe not in reponse.text  # FastAPI renverrait la saisie
    assert db["users"].count_documents({}) == 1


def test_erreur_sans_mot_de_passe(db: Database) -> None:
    client = _navigateur()
    sans_email = client.post("/auth/register", json={"mot_de_passe": MOT_DE_PASSE})
    assert sans_email.status_code == 422 and MOT_DE_PASSE not in sans_email.text
    assert sans_email.json()["detail"][0]["loc"] == ["body", "email"]
    # Un caractère Unicode impossible est une erreur de saisie, pas une panne.
    corps = '{"email": "a@example.com", "mot_de_passe": "\\ud800 un baobab"}'
    en_tetes = {"Content-Type": "application/json"}
    assert client.post("/auth/register", content=corps, headers=en_tetes).status_code == 422


def test_connexion(db: Database) -> None:
    client = _navigateur()
    reponse = _connecter(client, " AWA@example.com ")
    assert reponse.status_code == 200
    assert (reponse.json()["token_type"], reponse.json()["expires_in"]) == ("bearer", 900)
    assert _moi(client, reponse.json()["access_token"]).json()["email"] == EMAIL
    # Le jeton de renouvellement n'est que dans le cookie, et la base n'en a qu'une empreinte.
    cookie = reponse.headers["set-cookie"].lower()
    for protection in ("httponly", "secure", "samesite=strict", "path=/auth", "max-age=604800"):
        assert protection in cookie
    session = db["sessions"].find_one()
    assert session is not None and session["jeton"] not in client.cookies["refresh_token"]


def test_connexion_refusee(db: Database) -> None:
    client = _navigateur()
    mauvais, inconnu = _connecter(client, mdp="mauvais"), _connecter(client, "x@example.com")
    # Même réponse : elle ne dit pas si le compte existe.
    assert (mauvais.status_code, mauvais.json()) == (401, inconnu.json())
    assert inconnu.status_code == 401
    # Deux mots de passe aux 72 premiers octets identiques restent différents.
    long = "a" * 72
    assert _inscrire(client, "long@example.com", long).status_code == 201
    assert _connecter(client, "long@example.com", long + "b").status_code == 401
    assert _connecter(client, "long@example.com", long).status_code == 200


def test_trop_d_essais(db: Database) -> None:
    client = _navigateur()
    for _ in range(auth.ECHECS_MAX):
        assert _connecter(client, mdp="mauvais").status_code == 401
    assert _connecter(client).status_code == 429  # même avec le bon mot de passe
    # Un quart d'heure plus tard, le compte est de nouveau ouvert.
    db["login_failures"].update_many({}, {"$set": {"date": datetime.now(UTC) - auth.DUREE_ECHECS}})
    assert _connecter(client).status_code == 200
    assert db["login_failures"].count_documents({}) == 0


def test_renouvellement(db: Database) -> None:
    client, voleur = _navigateur(), _navigateur()
    _connecter(client)
    ancien = client.cookies["refresh_token"]
    reponse = client.post("/auth/refresh")
    assert _moi(client, reponse.json()["access_token"]).status_code == 200
    assert client.cookies["refresh_token"] != ancien
    # L'ancien jeton revient : la session est fermée, aussi pour celui qui a le nouveau.
    voleur.cookies.set("refresh_token", ancien)
    assert voleur.post("/auth/refresh").status_code == 401
    assert client.post("/auth/refresh").status_code == 401


def test_session_finie(db: Database) -> None:
    client = _navigateur()
    assert client.post("/auth/refresh").status_code == 401  # jamais connecté
    _connecter(client)
    db["sessions"].update_many({}, {"$set": {"expire_le": datetime.now(UTC)}})
    assert client.post("/auth/refresh").status_code == 401


def test_deconnexion(db: Database) -> None:
    client, autre = _navigateur(), _navigateur()
    _connecter(client)
    _connecter(autre)
    ancien = client.cookies["refresh_token"]
    assert client.post("/auth/logout").status_code == 204
    assert "refresh_token" not in client.cookies
    client.cookies.set("refresh_token", ancien)
    assert client.post("/auth/refresh").status_code == 401
    assert autre.post("/auth/refresh").status_code == 200  # un autre appareil reste connecté


def test_jeton_d_acces_refuse(db: Database) -> None:
    client = _navigateur()
    user = db["users"].find_one()
    assert user is not None
    demain = datetime.now(UTC) + timedelta(days=1)
    bon = {"sub": user["_id"], "exp": demain}
    assert _moi(client, jwt.encode(bon, CLE, "HS256")).status_code == 200
    refuses = [
        jwt.encode({**bon, "exp": datetime.now(UTC) - timedelta(seconds=1)}, CLE, "HS256"),
        jwt.encode(bon, "une-autre-cle-" * 4, "HS256"),
        jwt.encode(bon, "", "none"),
        jwt.encode({"sub": user["_id"]}, CLE, "HS256"),  # sans fin de validité
        jwt.encode({**bon, "sub": "inconnu"}, CLE, "HS256"),
        "n'importe quoi",
    ]
    assert [_moi(client, jeton).status_code for jeton in refuses] == [401] * len(refuses)
    assert client.get("/auth/me").status_code == 401


def test_cle_trop_courte(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "JWT_SECRET", "")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        _connecter(_navigateur())
