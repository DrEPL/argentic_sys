"""Alertes internes à l'équipe, envoyées par email (CDC F04-07).

Une alerte est d'abord rangée dans la collection ``alertes_internes``, puis envoyée. Si l'email ne
part pas (machine hors ligne, serveur SMTP non renseigné), elle repart au passage suivant. Un seul
email regroupe toutes les alertes en attente.

Usage : ``python -m brvm_agents.alertes``  (envoie un email de test)
"""

from __future__ import annotations

import logging
import smtplib
import ssl
import uuid
from datetime import UTC, date, datetime
from email.message import EmailMessage

from pymongo import ASCENDING
from pymongo.collection import Collection

from .config import ALERTES_DESTINATAIRE, SMTP_HOST, SMTP_PASSWORD, SMTP_PORT, SMTP_USER

logger = logging.getLogger(__name__)

COLLECTION = "alertes_internes"
DELAI_SMTP = 30  # secondes


def deposer(boite: Collection, seance: str, message: str, cle: str | None = None) -> None:
    """Range une alerte à envoyer. Avec ``cle``, une alerte déjà déposée n'est pas répétée."""
    logger.error("Alerte, séance du %s : %s", seance, message)
    alerte = {"seance": seance, "message": message, "creee": datetime.now(UTC), "envoyee": None}
    boite.update_one({"_id": cle or uuid.uuid4().hex}, {"$setOnInsert": alerte}, upsert=True)


def retirer(boite: Collection, prefixe: str) -> None:
    """Retire les alertes pas encore envoyées dont la clé commence par ``prefixe``."""
    boite.delete_many({"_id": {"$regex": f"^{prefixe}"}, "envoyee": None})


def envoyer_email(sujet: str, corps: str) -> bool:
    """Envoie un email à l'équipe. Un échec est journalisé, jamais propagé."""
    if not (SMTP_USER and SMTP_PASSWORD):
        logger.warning("Email non envoyé (%s) : SMTP_USER ou SMTP_PASSWORD non renseigné", sujet)
        return False
    email = EmailMessage()
    email["Subject"] = f"[BRVM·AI] {sujet}"
    email["From"] = SMTP_USER
    email["To"] = ALERTES_DESTINATAIRE
    email.set_content(corps)
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=DELAI_SMTP) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(SMTP_USER, SMTP_PASSWORD)
            smtp.send_message(email)
    except (OSError, ValueError) as exc:  # OSError couvre les erreurs réseau, TLS et SMTP
        logger.error("Email non envoyé (%s) : %s", sujet, exc)
        return False
    return True


def envoyer_en_attente(boite: Collection) -> int:
    """Envoie en un seul email les alertes en attente. Retourne le nombre d'alertes envoyées."""
    attente = list(boite.find({"envoyee": None}).sort("creee", ASCENDING))
    if not attente:
        return 0
    lignes = [f"- {date.fromisoformat(a['seance']):%d/%m/%Y} : {a['message']}" for a in attente]
    nombre = "1 alerte" if len(attente) == 1 else f"{len(attente)} alertes"
    if not envoyer_email(f"{nombre} du batch du soir", "\n".join(lignes)):
        return 0
    boite.update_many(
        {"_id": {"$in": [a["_id"] for a in attente]}}, {"$set": {"envoyee": datetime.now(UTC)}}
    )
    return len(attente)


def main() -> int:
    logging.basicConfig(format="%(message)s")
    if not envoyer_email("email de test", "Les alertes du batch du soir arriveront ici."):
        return 1
    print(f"Email de test envoyé à {ALERTES_DESTINATAIRE}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
