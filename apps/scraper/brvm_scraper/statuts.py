"""Statut de cotation des actions : suspensions, reprises, radiations et admissions (CDC F01-11).

Le BOC fait foi : il écrit « SP » à la place des cours d'un titre suspendu, et un titre radié n'y
figure plus. À chaque passage du batch, ``actualiser`` compare ces mentions, rangées par la collecte
dans le journal de ``data_quality``, au dernier statut connu. L'historique antérieur aux bulletins
collectés vient des avis officiels de la BRVM, chargés une fois par la commande ci-dessous.

Chaque fiche d'``instruments`` porte une liste ``statuts``, dans l'ordre des dates :
``{statut, depuis, avis, document}``, avec un statut parmi ``cote``, ``suspendu`` et ``radie``. Sans
liste, le titre est coté et n'a jamais changé de statut à notre connaissance.

Usage : ``python -m brvm_scraper.statuts``  (relançable sans risque)
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta
from typing import Any, NamedTuple

from pymongo import ASCENDING, MongoClient
from pymongo.database import Database

from .backfill import OHLCV_COLLECTION, fetch_github
from .config import MONGO_DB, MONGO_URI
from .horodatage import MODIFIE, ecrire

COTE, SUSPENDU, RADIE = "cote", "suspendu", "radie"
ABSENCES_RADIATION = 5  # bulletins consécutifs sans le titre avant de le dire radié
AVIS_VOISIN = timedelta(days=5)  # écart admis entre la date tirée d'un avis et celle du BOC

ADMISSION, SUSPENSION, REPRISE = "first_listing_result", "trading_suspension", "trading_resumed"
_DATE_FICHIER_RE = re.compile(r"/(\d{8})_")
_NUMERO_RE = re.compile(r"avis_n?(?:deg)?_?(\d+)", re.IGNORECASE)

Statut = dict[str, Any]


class Avis(NamedTuple):
    """Avis officiel de la BRVM qui change le statut d'un titre."""

    date: datetime
    ticker: str
    categorie: str
    numero: str | None
    document: str | None


def reference_avis(document: str | None, annee: int) -> str | None:
    """Numéro officiel d'un avis (« 270-2026 »), lu dans le nom de son PDF."""
    numero = _NUMERO_RE.search(document or "")
    return f"{int(numero.group(1))}-{annee}" if numero else None


def lire_avis(blob: bytes) -> list[Avis]:
    """Avis d'admission, de suspension et de reprise du dépôt public, du plus ancien au plus récent.

    La date retenue est celle de l'avis, écrite dans le nom du PDF : la mise en ligne peut être plus
    tardive d'un ou deux jours.
    """
    avis = []
    for e in json.loads(blob)["events"]:
        if e["category"] not in (ADMISSION, SUSPENSION, REPRISE) or not e.get("ticker"):
            continue
        document = e.get("document_url")
        date_fichier = _DATE_FICHIER_RE.search(document or "")
        if date_fichier:
            jour = datetime.strptime(date_fichier.group(1), "%Y%m%d")
        else:
            jour = datetime.fromisoformat(e["published_at"])
        reference = reference_avis(document, jour.year)
        avis.append(Avis(jour, e["ticker"], e["category"], reference, document))
    return sorted(avis, key=lambda a: (a.date, a.ticker))


def reconstituer(avis: list[Avis], cours: list[datetime], seances: list[datetime]) -> list[Statut]:
    """Historique des statuts d'un titre d'après ses avis et les dates de ses cours.

    Une suspension commence à la première séance sans cours à partir de l'avis, et finit au premier
    cours qui suit l'avis de reprise. Faute d'avis de reprise (Oragroup en 2020, par exemple), le
    premier cours publié ensuite vaut reprise.
    """
    statuts: list[Statut] = []

    def noter(statut: str, depuis: datetime, source: Avis | None) -> None:
        if statuts and statuts[-1]["statut"] == statut:
            return  # avis de prolongation, ou publié deux fois
        reference = {"avis": source.numero, "document": source.document} if source else {}
        statuts.append({"statut": statut, "depuis": depuis, **reference})

    cotees = set(cours)
    for i, a in enumerate(avis):
        if a.categorie == ADMISSION:
            noter(COTE, a.date, a)
        elif a.categorie == REPRISE:
            noter(COTE, next((c for c in cours if c >= a.date), a.date), a)
        else:
            debut = next((s for s in seances if s >= a.date and s not in cotees), a.date)
            noter(SUSPENDU, debut, a)
            suivant = avis[i + 1] if i + 1 < len(avis) else None
            if suivant is None or suivant.categorie != REPRISE:
                cours_suivant = next((c for c in cours if c > debut), None)
                if cours_suivant and (suivant is None or cours_suivant <= suivant.date):
                    noter(COTE, cours_suivant, None)
    return statuts


def _entree(connus: list[Statut], statut: str, jour: datetime) -> Statut:
    """Changement daté du BOC, qui garde la référence de l'avis si celui-ci est déjà connu."""
    for s in connus:
        if s["statut"] == statut and abs(s["depuis"] - jour) <= AVIS_VOISIN:
            return {**s, "depuis": jour}
    return {"statut": statut, "depuis": jour}


def prolonger(statuts: list[Statut], etats: list[tuple[datetime, str | None]]) -> list[Statut]:
    """Prolonge un historique avec l'état lu dans chaque bulletin, dans l'ordre des dates.

    ``etats`` : (séance, ``cote`` ou ``suspendu``, None si le titre est absent du bulletin). Les
    changements déjà notés sur la période sont recalculés, ce qui remet à sa place un bulletin
    arrivé en retard.
    """
    debut = etats[0][0]
    suite = [s for s in statuts if s["depuis"] <= debut]
    absences: list[datetime] = []
    for seance, lu in etats:
        jour, etat = seance, lu
        if etat is None:
            absences.append(seance)
            if len(absences) < ABSENCES_RADIATION:
                continue
            jour, etat = absences[0], RADIE
        else:
            absences = []
        if etat == (suite[-1]["statut"] if suite else COTE):
            continue
        suite.append(_entree(statuts, etat, jour))
    return suite


def actualiser(db: Database, debut: datetime | None = None) -> list[Statut]:
    """Met à jour les statuts d'après les bulletins collectés depuis ``debut`` (défaut : tous).

    Returns
    -------
    list[dict]
        Changements : ticker, statut et date d'effet (AAAA-MM-JJ).
    """
    lignes: dict[str, dict[datetime, str]] = {}
    filtre: dict[str, Any] = {"journal": {"$exists": True}}
    if debut is not None:
        filtre["date"] = {"$gte": debut}
    for doc in db["data_quality"].find(filtre):
        motifs = {entree["motif"] for entree in doc["journal"]}
        etat = SUSPENDU if SUSPENDU in motifs else COTE
        lignes.setdefault(doc["ticker"], {})[doc["date"]] = etat
    seances = sorted({jour for etats in lignes.values() for jour in etats})

    changements: list[Statut] = []
    for fiche in list(db["instruments"].find({}, {"ticker": 1, "statuts": 1})):
        ticker, avant = fiche["ticker"], fiche.get("statuts", [])
        etats = lignes.get(ticker, {})
        suivies = seances
        if seances and seances[0] not in etats and not _deja_lu(db, ticker, seances[0]):
            # Premier bulletin où le titre est lu : ses absences d'avant ne disent rien.
            suivies = [s for s in seances if etats and s >= min(etats)]
        if not suivies:
            continue
        base = avant
        if suivies[0] != seances[0] and not _a_un_cours_avant(db, ticker, suivies[0]):
            base = [_entree(avant, COTE, suivies[0])]  # admission
        apres = prolonger(base, [(s, etats.get(s)) for s in suivies])
        if apres == avant:
            continue
        db["instruments"].update_one({"_id": fiche["_id"]}, {"$set": {"statuts": apres}, **MODIFIE})
        connus = {(s["statut"], s["depuis"]) for s in avant}
        changements += [
            {"ticker": ticker, "statut": s["statut"], "depuis": f"{s['depuis']:%Y-%m-%d}"}
            for s in apres
            if (s["statut"], s["depuis"]) not in connus
        ]
    return changements


def titres_cotes(db: Database, seance: datetime | None) -> set[str]:
    """Titres ni suspendus ni radiés à la date ``seance``."""
    cotes = set()
    for fiche in db["instruments"].find():
        statuts = [s for s in fiche.get("statuts", []) if seance and s["depuis"] <= seance]
        if not statuts or statuts[-1]["statut"] == COTE:
            cotes.add(fiche["ticker"])
    return cotes


def _deja_lu(db: Database, ticker: str, avant: datetime) -> bool:
    filtre = {"ticker": ticker, "journal": {"$exists": True}, "date": {"$lt": avant}}
    return db["data_quality"].find_one(filtre) is not None


def _a_un_cours_avant(db: Database, ticker: str, jour: datetime) -> bool:
    filtre = {"ticker": ticker, "date": {"$lt": jour}}
    return db[OHLCV_COLLECTION].find_one(filtre) is not None


def charger_historique(db: Database, blob: bytes) -> dict[str, list[Statut]]:
    """Reconstitue les statuts depuis les avis, puis applique les bulletins déjà collectés."""
    seances = sorted(db[OHLCV_COLLECTION].distinct("date"))
    par_titre: dict[str, list[Avis]] = {}
    for a in lire_avis(blob):
        par_titre.setdefault(a.ticker, []).append(a)
    for ticker, avis in par_titre.items():
        barres = db[OHLCV_COLLECTION].find({"ticker": ticker}, {"date": 1}).sort("date", ASCENDING)
        statuts = reconstituer(avis, [b["date"] for b in barres], seances)
        db["instruments"].bulk_write(
            [ecrire({"ticker": ticker}, {"statuts": statuts}, creer=False)]
        )
    actualiser(db)
    fiches = db["instruments"].find({"statuts.0": {"$exists": True}}).sort("ticker", ASCENDING)
    return {f["ticker"]: f["statuts"] for f in fiches}


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="brvm-statuts",
        description="Charge l'historique des suspensions, reprises et admissions dans instruments.",
    ).parse_args(argv)
    blob = fetch_github("events.json")
    if blob is None:
        print("Avis introuvables : le dépôt public ne répond pas.")
        return 1
    client: MongoClient = MongoClient(MONGO_URI)
    historique = charger_historique(client[MONGO_DB], blob)
    client.close()
    for ticker, statuts in historique.items():
        print(ticker, " | ".join(f"{s['statut']} {s['depuis']:%d/%m/%Y}" for s in statuts))
    suspendus = [t for t, statuts in historique.items() if statuts[-1]["statut"] == SUSPENDU]
    print(f"\n{len(historique)} titres avec un historique. Suspendus : {', '.join(suspendus)}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
