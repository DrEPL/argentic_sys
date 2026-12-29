"""Lecture des registres JSON du dépôt public (avis, dividendes, fondamentaux)."""

from __future__ import annotations

from .backfill import RAW_PREFIX, fetch_github
from .storage import ObjectStore

PART_MIN = 0.9  # part des fiches déjà en base à retrouver dans un registre pour y croire


class RegistreError(RuntimeError):
    """Le dépôt public est injoignable ou incomplet : la base garde sa dernière version."""


def telecharger_registre(objets: ObjectStore, fichier: str) -> bytes:
    """Télécharge un registre et en garde une copie dans MinIO."""
    blob = fetch_github(fichier)
    if blob is None:
        raise RegistreError(f"dépôt public injoignable ({fichier})")
    objets.save_object(f"{RAW_PREFIX}/{fichier}", blob, "application/json")
    return blob


def verifier_registre(lues: int, connues: int) -> None:
    """Refuse un registre vide, ou qui a perdu trop de fiches pour être crédible."""
    if lues == 0 or lues < PART_MIN * connues:
        raise RegistreError(f"registre incomplet : {lues} fiches lues, {connues} en base")
