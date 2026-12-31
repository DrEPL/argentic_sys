"""Notations des émetteurs (F01-05) : États, institutions et sociétés, collection ``notations``.

``notations.csv`` est tenu à la main : une ligne par note, avec sa date et sa source. ``emetteur``
est le code de l'obligation quand la note est la sienne, comme pour les fonds (FCTC). Les agences
ne publient pas de flux libre et les notes des États ne passent pas par la BRVM. Les fiches
Bloomfield que la BRVM publie ensuite pour les sociétés cotées sont lues automatiquement ; les
autres avis (GCR, WARA), sans tableau fixe, sont signalés pour être ajoutés au fichier.
"""

from __future__ import annotations

import csv
import io
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import pdfplumber
import requests
from pymongo import ASCENDING, UpdateOne
from pymongo.database import Database

from .boc import SiteBRVMError, telecharger_pdf

logger = logging.getLogger(__name__)

NOTATIONS_COLLECTION = "notations"
CLE = ("emetteur", "agence", "echelle", "date")
RELEVE = datetime(2026, 12, 28)  # les avis publiés jusque-là sont dans notations.csv
AVIS_MAX = 5  # avis lus par passage, pour ménager le site de la BRVM
_LIGNE = re.compile(
    r"(long|court)\s+terme\s+(?:(?:en\s+)?monnaie\s+locale\s+)?(?:F\s?CFA|XOF|CFA)\s+"
    r"(\S+)\s+(\S+)\s+"
    r"(\d{2}/\d{2}/\d{4})\s+(stable|positive|n[ée]gative)",
    re.IGNORECASE,
)
_NOTE = {"long": re.compile(r"[ABC]{1,3}[+-]?|D"), "court": re.compile(r"A[1-5][+-]?|[BCD]")}


def lire_fichier() -> list[dict[str, Any]]:
    """Notes tenues à la main dans ``notations.csv``."""
    with (Path(__file__).parent / "notations.csv").open(encoding="utf-8") as f:
        notes: list[dict[str, Any]] = [
            {champ: valeur or None for champ, valeur in ligne.items()}
            for ligne in csv.DictReader(f)
        ]
    for note in notes:
        for champ in ("date", "fin_validite"):
            note[champ] = datetime.fromisoformat(note[champ]) if note[champ] else None
    return notes


def lire_fiche_bloomfield(texte: str) -> dict[str, Any] | None:
    """Notes actuelles d'une fiche Bloomfield, ou None si le tableau n'est pas reconnu.

    L'ordre des colonnes « note actuelle » et « note précédente » varie d'une fiche à l'autre.
    """
    actuelle = re.search(r"note\s*actu", texte, re.IGNORECASE)
    precedente = re.search(r"note\s*pr[ée]c", texte, re.IGNORECASE)
    if not (re.search("bloomfield", texte, re.IGNORECASE) and actuelle and precedente):
        return None
    colonne = 2 if actuelle.start() < precedente.start() else 3
    lignes = {m[1].lower(): m for m in _LIGNE.finditer(texte)}
    notes = {terme: m[colonne].upper() for terme, m in lignes.items()}
    if set(notes) != set(_NOTE) or any(not _NOTE[t].fullmatch(n) for t, n in notes.items()):
        return None
    return {
        "agence": "Bloomfield",
        "echelle": "monnaie locale",
        "long_terme": notes["long"],
        "court_terme": notes["court"],
        "perspective": lignes["long"][5].capitalize(),
        "fin_validite": datetime.strptime(lignes["long"][4], "%d/%m/%Y"),
    }


def _ranger(db: Database, notes: list[dict[str, Any]]) -> None:
    db[NOTATIONS_COLLECTION].bulk_write(
        [UpdateOne({c: note[c] for c in CLE}, {"$set": note}, upsert=True) for note in notes]
    )


def _lire_avis(session: requests.Session, avis: dict[str, Any]) -> dict[str, Any] | None:
    pdf = telecharger_pdf(session, avis["document"])
    if pdf is None or not avis["ticker"]:
        return None
    with pdfplumber.open(io.BytesIO(pdf)) as document:
        texte = "\n".join(page.extract_text() for page in document.pages)
    note = lire_fiche_bloomfield(texte)
    commun = {"emetteur": avis["ticker"], "date": avis["published_at"], "source": avis["document"]}
    return note and note | commun


def actualiser(db: Database) -> list[str]:
    """Range le fichier et les fiches Bloomfield nouvelles. Retourne les PDF à lire à la main.

    Les PDF ne sont pas archivés. Si le site ne répond pas, l'avis est relu au passage suivant.
    """
    db[NOTATIONS_COLLECTION].create_index([(champ, ASCENDING) for champ in CLE], unique=True)
    _ranger(db, lire_fichier())
    evenements = db["corporate_events"]
    nouveaux = evenements.find(
        {
            "famille": "notation",
            "published_at": {"$gt": RELEVE},
            "document": {"$ne": None},
            "notation_lue": {"$exists": False},
        }
    )
    a_lire = []
    session = requests.Session()
    for avis in nouveaux.sort("published_at", ASCENDING).limit(AVIS_MAX):
        try:
            note = _lire_avis(session, avis)
        except SiteBRVMError as exc:
            logger.warning("Avis de notation non lu (%s) : %s", exc, avis["document"])
            break
        if note:
            _ranger(db, [note])
        else:
            a_lire.append(avis["document"])
        evenements.update_one({"_id": avis["_id"]}, {"$set": {"notation_lue": bool(note)}})
    return a_lire
