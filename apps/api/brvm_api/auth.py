"""Comptes et connexion : email, mot de passe et jetons (CDC §6.1.1).

La connexion donne deux jetons :

- le jeton d'accès, un JWT valable 15 minutes, à envoyer dans l'en-tête ``Authorization`` ;
- le jeton de renouvellement, valable 7 jours, que le navigateur garde dans un cookie que le code de
  la page ne peut pas lire. Il est remplacé à chaque usage.

Si un jeton de renouvellement déjà remplacé revient, il a pu être volé : la session est fermée. La
base ne garde que des empreintes, bcrypt pour les mots de passe et SHA-256 pour les jetons.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

import bcrypt
import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr, field_validator
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from . import config
from .db import get_db

DUREE_ACCES = timedelta(minutes=15)
DUREE_SESSION = timedelta(days=7)
ALGORITHME = "HS256"
CLE_MIN = 32  # octets, la taille d'une empreinte HS256
COUT_BCRYPT = 12  # valeur de la bibliothèque ; un de plus double le temps de calcul
MOT_DE_PASSE_MIN = 12  # caractères
MOT_DE_PASSE_MAX = 72  # octets : bcrypt ne lit pas plus loin
EMAIL_MAX = 254
ECHECS_MAX = 10  # par compte, pendant DUREE_ECHECS
DUREE_ECHECS = timedelta(minutes=15)
COOKIE: dict[str, Any] = {
    "key": "refresh_token",
    "path": "/auth",
    "httponly": True,
    "secure": True,
    "samesite": "strict",
}

router = APIRouter(prefix="/auth", tags=["comptes"])
_porteur = OAuth2PasswordBearer(tokenUrl="auth/login")


class Inscription(BaseModel):
    email: EmailStr
    mot_de_passe: str

    @field_validator("mot_de_passe")
    @classmethod
    def _longueur(cls, valeur: str) -> str:
        if len(valeur) < MOT_DE_PASSE_MIN:
            raise ValueError(f"au moins {MOT_DE_PASSE_MIN} caractères")
        if len(valeur.encode()) > MOT_DE_PASSE_MAX:
            raise ValueError(f"au plus {MOT_DE_PASSE_MAX} octets (un accent en compte deux)")
        return valeur


class Utilisateur(BaseModel):
    user_id: str
    email: str
    created_at: datetime


class Acces(BaseModel):
    """Jeton d'accès. Le jeton de renouvellement est dans le cookie de la réponse."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int = int(DUREE_ACCES.total_seconds())


def _cle() -> str:
    if len(config.JWT_SECRET.encode()) < CLE_MIN:
        raise RuntimeError(f"JWT_SECRET doit faire au moins {CLE_MIN} octets (voir .env.example).")
    return config.JWT_SECRET


def _hacher(mot_de_passe: str) -> bytes:
    return bcrypt.hashpw(mot_de_passe.encode(), bcrypt.gensalt(COUT_BCRYPT))


@lru_cache(maxsize=1)
def _leurre() -> bytes:
    """Empreinte comparée quand le compte n'existe pas : la réponse prend le même temps."""
    return _hacher(secrets.token_urlsafe())


def _verifier(mot_de_passe: str, empreinte: bytes) -> bool:
    octets = mot_de_passe.encode()
    # Tronqué, un mot de passe trop long pourrait passer : il est refusé après le même calcul.
    return bcrypt.checkpw(octets[:MOT_DE_PASSE_MAX], empreinte) and len(octets) <= MOT_DE_PASSE_MAX


def _sha256(jeton: str) -> str:
    return hashlib.sha256(jeton.encode()).hexdigest()


def _refus(detail: str) -> HTTPException:
    return HTTPException(401, detail, headers={"WWW-Authenticate": "Bearer"})


def _utilisateur(user: dict[str, Any]) -> Utilisateur:
    creation = user["created_at"].replace(tzinfo=UTC)  # MongoDB rend les dates sans fuseau
    return Utilisateur(user_id=user["_id"], email=user["email"], created_at=creation)


def _donner_jetons(reponse: Response, user_id: str, session: str, jeton: str) -> Acces:
    """Pose le cookie de renouvellement et retourne le jeton d'accès."""
    maintenant = datetime.now(UTC)
    acces = jwt.encode(
        {"sub": user_id, "iat": maintenant, "exp": maintenant + DUREE_ACCES}, _cle(), ALGORITHME
    )
    duree = int(DUREE_SESSION.total_seconds())
    reponse.set_cookie(**COOKIE, value=f"{session}.{jeton}", max_age=duree)
    reponse.headers["Cache-Control"] = "no-store"
    return Acces(access_token=acces)


def utilisateur_courant(
    jeton: str = Depends(_porteur), db: Database = Depends(get_db)
) -> Utilisateur:
    """Dépendance FastAPI : l'utilisateur connecté, ou une erreur 401."""
    try:
        contenu = jwt.decode(
            jeton, _cle(), algorithms=[ALGORITHME], options={"require": ["exp", "sub"]}
        )
    except jwt.InvalidTokenError as exc:
        raise _refus("Jeton d'accès invalide ou expiré") from exc
    user = db["users"].find_one({"_id": contenu["sub"]})
    if user is None:
        raise _refus("Ce compte n'existe plus")
    return _utilisateur(user)


@router.post("/register", response_model=Utilisateur, status_code=201)
def register(demande: Inscription, db: Database = Depends(get_db)) -> Utilisateur:
    """Crée un compte."""
    user = {
        "_id": uuid.uuid4().hex,
        "email": demande.email.lower(),
        "mot_de_passe": _hacher(demande.mot_de_passe),
        "created_at": datetime.now(UTC),
    }
    try:
        db["users"].insert_one(user)
    except DuplicateKeyError as exc:
        raise HTTPException(409, "Un compte existe déjà avec cet email") from exc
    return _utilisateur(user)


@router.post("/login", response_model=Acces)
def login(
    reponse: Response,
    formulaire: OAuth2PasswordRequestForm = Depends(),
    db: Database = Depends(get_db),
) -> Acces:
    """Ouvre une session. `username` est l'email.

    Après 10 échecs en 15 minutes sur un même compte, tout essai est refusé, même avec le bon mot de
    passe.
    """
    maintenant = datetime.now(UTC)
    email = formulaire.username.strip().lower()[:EMAIL_MAX]
    echecs = db["login_failures"]
    recents = {"email": email, "date": {"$gt": maintenant - DUREE_ECHECS}}
    if echecs.count_documents(recents) >= ECHECS_MAX:
        attente = str(int(DUREE_ECHECS.total_seconds()))
        raise HTTPException(429, "Trop d'essais, réessayez plus tard", {"Retry-After": attente})
    user = db["users"].find_one({"email": email})
    if not _verifier(formulaire.password, user["mot_de_passe"] if user else _leurre()) or not user:
        echecs.insert_one({"email": email, "date": maintenant})
        raise _refus("Email ou mot de passe incorrect")
    echecs.delete_many({"email": email})
    session, jeton = uuid.uuid4().hex, secrets.token_urlsafe(32)
    db["sessions"].insert_one(
        {
            "_id": session,
            "user_id": user["_id"],
            "jeton": _sha256(jeton),
            "created_at": maintenant,
            "expire_le": maintenant + DUREE_SESSION,
        }
    )
    return _donner_jetons(reponse, user["_id"], session, jeton)


@router.post("/refresh", response_model=Acces)
def refresh(
    reponse: Response,
    refresh_token: str = Cookie(""),
    db: Database = Depends(get_db),
) -> Acces:
    """Donne un nouveau jeton d'accès et remplace le jeton de renouvellement."""
    maintenant = datetime.now(UTC)
    session, _, ancien = refresh_token.partition(".")
    nouveau = secrets.token_urlsafe(32)
    # Vérifié et remplacé d'un seul geste : deux appels simultanés ne peuvent pas réussir tous deux.
    trouvee = db["sessions"].find_one_and_update(
        {"_id": session, "jeton": _sha256(ancien), "expire_le": {"$gt": maintenant}},
        {"$set": {"jeton": _sha256(nouveau), "expire_le": maintenant + DUREE_SESSION}},
    )
    if trouvee is None:
        db["sessions"].delete_one({"_id": session})
        raise _refus("Session expirée ou fermée, reconnectez-vous")
    return _donner_jetons(reponse, trouvee["user_id"], session, nouveau)


@router.post("/logout", status_code=204)
def logout(
    reponse: Response,
    refresh_token: str = Cookie(""),
    db: Database = Depends(get_db),
) -> None:
    """Ferme la session. Le jeton d'accès déjà donné reste valable jusqu'à sa fin (15 minutes)."""
    db["sessions"].delete_one({"_id": refresh_token.partition(".")[0]})
    reponse.delete_cookie(**COOKIE)


@router.get("/me", response_model=Utilisateur)
def me(utilisateur: Utilisateur = Depends(utilisateur_courant)) -> Utilisateur:
    """Compte de l'utilisateur connecté."""
    return utilisateur
