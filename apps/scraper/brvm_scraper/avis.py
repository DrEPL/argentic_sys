"""Avis officiels de la BRVM : classement, archivage des PDF (CDC F01-03).

Le dépôt public suit chaque jour les pages d'avis de la BRVM. ``ranger_avis`` recopie son registre
dans ``corporate_events``, avec notre propre classement en familles. ``archiver_pdf`` télécharge
ensuite les documents depuis brvm.org, qui impose 10 secondes entre deux requêtes : le batch en
archive quelques-uns par passage, jusqu'à avoir tout l'historique (environ 6 300 PDF et 7 Go).

Usage :
    python -m brvm_scraper.avis             (avis et dividendes, sans PDF ; relançable)
    python -m brvm_scraper.avis --pdf 500   (archive en plus 500 PDF, environ 1 h 45)
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import requests
from pymongo import ASCENDING, MongoClient, UpdateOne
from pymongo.database import Database

from .backfill import RAW_PREFIX, fetch_github
from .boc import SiteBRVMError, telecharger_pdf
from .config import MONGO_DB, MONGO_URI
from .dividendes import RegistreError, ranger_dividendes, verifier_registre
from .statuts import ADMISSION, REPRISE, SUSPENSION, charger_historique, reference_avis
from .storage import ObjectStore

logger = logging.getLogger(__name__)

AVIS_COLLECTION = "corporate_events"
PDF_PAR_PASSAGE = 40  # environ 8 minutes ; avec 5 passages par jour, l'historique prend un mois
PANNES_MAX = 2  # échecs de suite avant de ne plus interroger le site
# Documents de la BRVM pas encore archivés. Les quelques liens vers RichBourse ne sont pas repris.
A_ARCHIVER = {
    "document": {"$regex": r"^https://www\.brvm\.org/.*\.pdf$"},
    "archive": {"$exists": False},
}

_FAMILLES = {
    "dividende": (
        "dividend_announcement",
        "dividend_ex_date",
        "dividend_payment",
        "dividend_amount_change",
    ),
    "assemblee": ("ag_announcement", "ag_meeting", "resolution_project"),
    "comptes": (
        "activity_report",
        "annual_report",
        "auditor_report",
        "company_report",
        "financial_results",
        "financial_statements",
    ),
    "notation": ("rating",),
    "capital": (
        "bonus_issue",
        "capital_operation_notice",
        "capital_reduction",
        "rights_delisting",
        "rights_issue",
        "shares_admitted",
        "stock_split",
        "theoretical_value_notice",
    ),
    "cotation": (
        "first_listing",
        ADMISSION,
        "symbol_change",
        REPRISE,
        SUSPENSION,
        "transaction_cancelled",
    ),
    "marche": ("index_change", "index_composition", "market_calendar", "market_closed"),
    "societe": ("communique", "company_notice", "management_change"),
}
FAMILLE = {categorie: famille for famille, liste in _FAMILLES.items() for categorie in liste}
# Ordre d'archivage : 0 pour ce qui touche au cours d'un titre, 2 pour les rapports annuels, qui
# pèsent à eux seuls plus de la moitié de l'archive, 1 pour le reste.
_PRIORITE = {
    "$switch": {
        "branches": [
            {"case": {"$in": ["$famille", ["dividende", "capital", "cotation"]]}, "then": 0},
            {"case": {"$eq": ["$categorie", "annual_report"]}, "then": 2},
        ],
        "default": 1,
    }
}


def _jour(valeur: str | None) -> datetime | None:
    return datetime.fromisoformat(valeur) if valeur else None


def lire_registre(blob: bytes) -> list[dict[str, Any]]:
    """Avis du dépôt public, au format de ``corporate_events``.

    ``date_effet`` n'est renseignée que si elle diffère de la publication par nature : tenue de
    l'assemblée, détachement, paiement, date d'effet d'un fractionnement. Un avis sans date de
    publication connue garde son année.
    """
    avis = []
    for e in json.loads(blob)["events"]:
        publication = _jour(e["published_at"])
        effet = _jour(e["event_at"]) if e["date_role"] != "publication" else None
        annee = e.get("reference_year") or int((e["published_at"] or e["reference_at"])[:4])
        document = e["document_url"] or None
        avis.append(
            {
                "_id": e["id"],
                "ticker": e["ticker"],
                "emetteur": e["issuer"],
                "famille": FAMILLE.get(e["category"], "autre"),
                "categorie": e["category"],
                "titre": e["title"],
                "published_at": publication,
                "date_effet": effet,
                "annee": annee,
                "exercice": e.get("fiscal_year"),
                "numero": reference_avis(document, publication.year if publication else annee),
                "document": document,
            }
        )
    return avis


def ranger_avis(db: Database, avis: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Met ``corporate_events`` au niveau du registre et retourne les avis nouveaux.

    La référence du PDF archivé est conservée. Un avis retiré du registre est supprimé.

    Raises
    ------
    RegistreError
        Si le registre a perdu trop d'avis pour être crédible.
    """
    collection = db[AVIS_COLLECTION]
    collection.create_index([("ticker", ASCENDING), ("published_at", ASCENDING)])
    collection.create_index([("document", ASCENDING)])
    connus = {d["_id"] for d in collection.find({}, {"_id": 1})}
    verifier_registre(len(avis), len(connus))
    collection.bulk_write(
        [UpdateOne({"_id": a["_id"]}, {"$set": a}, upsert=True) for a in avis], ordered=False
    )
    perdus = connus - {a["_id"] for a in avis}
    if perdus:
        collection.delete_many({"_id": {"$in": sorted(perdus)}})
    return [a for a in avis if a["_id"] not in connus]


def archiver_pdf(db: Database, objets: ObjectStore, maximum: int = PDF_PAR_PASSAGE) -> int:
    """Archive dans MinIO les PDF qui manquent encore. Retourne le nombre de PDF rangés.

    Le champ ``archive`` de l'avis porte la référence du fichier ; il vaut None quand la BRVM ne
    publie plus le document. Les avis de dividende et d'opérations sur titres passent en premier,
    les rapports annuels en dernier et, à priorité égale, les plus récents d'abord. Un document qui
    échoue passe après tous les autres au prochain essai.
    """
    collection = db[AVIS_COLLECTION]
    documents = collection.aggregate(
        [
            {"$match": A_ARCHIVER},
            {
                "$group": {
                    "_id": "$document",
                    "date": {"$max": "$published_at"},
                    "echecs": {"$max": {"$ifNull": ["$echecs_archive", 0]}},
                    "priorite": {"$min": _PRIORITE},
                }
            },
            {"$sort": {"echecs": 1, "priorite": 1, "date": -1, "_id": 1}},
            {"$limit": maximum},
        ]
    )
    session = requests.Session()
    ranges = pannes = 0
    for document in [d["_id"] for d in documents]:
        filtre = {"document": document}
        try:
            pdf = telecharger_pdf(session, document)
        except SiteBRVMError as exc:
            logger.warning("Avis non archivé (%s) : %s", exc, document)
            collection.update_many(filtre, {"$inc": {"echecs_archive": 1}})
            pannes += 1
            if pannes == PANNES_MAX:
                break
            continue
        pannes = 0
        archive = None
        if pdf is not None:
            cle = f"avis/{urlparse(document).path.rsplit('/', 1)[1]}"
            archive = objets.source(objets.save_object(cle, pdf, "application/pdf"))
            ranges += 1
        collection.update_many(filtre, {"$set": {"archive": archive}})
    return ranges


def mettre_a_jour(db: Database, objets: ObjectStore, pdf: int = PDF_PAR_PASSAGE) -> dict[str, Any]:
    """Met à jour les avis, les dividendes et les références d'avis des statuts de cotation.

    Returns
    -------
    dict
        ``avis`` : nombre d'avis en base ; ``nouveaux`` : avis ajoutés ; ``dividendes`` : bilan de
        ``ranger_dividendes`` ; ``pdf`` : PDF archivés pendant ce passage.

    Raises
    ------
    RegistreError
        Si le dépôt public ne répond pas, ou si son registre est incomplet.
    """
    blobs: dict[str, bytes] = {}
    for fichier in ("events.json", "dividendes.json"):
        blob = fetch_github(fichier)
        if blob is None:
            raise RegistreError(f"dépôt public injoignable ({fichier})")
        objets.save_object(f"{RAW_PREFIX}/{fichier}", blob, "application/json")
        blobs[fichier] = blob

    avis = lire_registre(blobs["events.json"])
    nouveaux = ranger_avis(db, avis)
    if {a["categorie"] for a in nouveaux} & {ADMISSION, SUSPENSION, REPRISE}:
        charger_historique(db, blobs["events.json"])
    return {
        "avis": len(avis),
        "nouveaux": len(nouveaux),
        "dividendes": ranger_dividendes(db, blobs["dividendes.json"]),
        "pdf": archiver_pdf(db, objets, pdf) if pdf else 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="brvm-avis", description="Met à jour les avis officiels et les dividendes."
    )
    parser.add_argument(
        "--pdf", type=int, default=0, metavar="N", help="archiver aussi N PDF (environ 12 s chacun)"
    )
    args = parser.parse_args(argv)
    client: MongoClient = MongoClient(MONGO_URI)
    try:
        db = client[MONGO_DB]
        bilan = mettre_a_jour(db, ObjectStore(), args.pdf)
        restants = len(db[AVIS_COLLECTION].distinct("document", A_ARCHIVER))
    except RegistreError as exc:
        print(f"Avis non mis à jour : {exc}.")
        return 1
    finally:
        client.close()
    print(json.dumps(bilan, ensure_ascii=False, indent=2))
    print(f"{restants} documents pas encore archivés.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
