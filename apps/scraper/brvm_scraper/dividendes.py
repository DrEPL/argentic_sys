"""Dividendes : brut, net, dates de détachement et de paiement (CDC F01-03).

Une fiche par titre et par exercice dans ``dividends``, tirée de trois sources :

- le dépôt public, qui suit le calendrier des paiements de la BRVM et lit certains avis ;
- le tableau « Opérations en cours » du BOC, qui annonce chaque paiement avec son montant brut et
  le taux de retenue, ou avec son montant net ;
- la colonne « Dernier dividende payé » du BOC, qui sert à confirmer le net (``confirme``).

Ordre de confiance pour les montants : avis lu, puis BOC, puis calendrier. Le net est celui d'une
personne physique. Le brut n'est connu qu'à partir de l'exercice 2024 : les avis plus anciens que
nous avons lus ne donnent que le net. Il reste vide quand aucune source ne le publie.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from pymongo import ASCENDING
from pymongo.database import Database

from .config import MONGO_COLLECTION_MARKET
from .horodatage import ecrire
from .operations import Operation, charger_operations
from .registre import verifier_registre

logger = logging.getLogger(__name__)

DIVIDENDES_COLLECTION = "dividends"
ECART_PAIEMENT = timedelta(days=15)  # deux dates plus proches désignent le même paiement
ECART_MONTANT = 0.01  # écart relatif admis entre deux sources (arrondis)

_PAIEMENT_RE = re.compile(
    r"Paiement de dividendes? de (?P<montant>\d[\d ]*(?:,\d+)?) (?P<devise>F CFA|cents de dollars) "
    r"(?P<net>net )?par action(?: \(IRVM applicable de (?P<taux>\d+(?:,\d+)?) % [^)]*\))?, "
    r"le (?P<date>\d{2}/\d{2}/\d{4})"
)
_DEVISES = {"F CFA": "FCFA", "cents de dollars": "USD_CENT"}

Fiche = dict[str, Any]


def _nombre(brut: str) -> float:
    return float(brut.replace(" ", "").replace(",", "."))


def _jour(valeur: str | None) -> datetime | None:
    return datetime.fromisoformat(valeur) if valeur else None


def _proches(a: float | None, b: float | None) -> bool:
    return a is not None and b is not None and abs(a - b) <= ECART_MONTANT * max(a, b)


def lire_fiches(blob: bytes) -> list[Fiche]:
    """Dividendes du dépôt public, au format de ``dividends``.

    Le calendrier de la BRVM ne dit pas toujours si un montant est brut ou net : dans ce cas les
    deux restent vides et le montant va dans ``montant_non_verifie``.
    """
    fiches = []
    for d in json.loads(blob)["all"]:
        net = d["dividende_net"]
        fiches.append(
            {
                "ticker": d["ticker"],
                "exercice": d["exercice"],
                "devise": d["devise"],
                "brut": d["dividende_brut"],
                "net": net,
                "taux_retenue_pct": d.get("dividende_net_taux_pct"),
                "montant_non_verifie": d["dividende_calendrier"] if net is None else None,
                "origine_montant": "avis"
                if d["dividende_net_source"] == "avis_pdf"
                else "calendrier",
                "date_annonce": _jour(d["date_annonce"]),
                "date_detachement": _jour(d["date_detachement"]),
                "date_paiement": _jour(d["date_paiement"]),
                "document": d["document_url"],
            }
        )
    return fiches


def anomalies_dates(fiche: Fiche) -> list[str]:
    """Incohérences entre l'annonce, le détachement et le paiement d'un dividende."""
    annonce, detachement, paiement = (
        fiche.get(f"date_{etape}") for etape in ("annonce", "detachement", "paiement")
    )
    controles = {
        "detachement_avant_annonce": annonce and detachement and detachement < annonce,
        "detachement_pas_avant_paiement": detachement and paiement and detachement >= paiement,
        "detachement_un_week_end": detachement and detachement.weekday() >= 5,
        "paiement_un_week_end": paiement and paiement.weekday() >= 5,
    }
    return [anomalie for anomalie, trouvee in controles.items() if trouvee]


def lire_paiement(texte: str) -> Fiche | None:
    """Montant et date d'un paiement annoncé dans le BOC, ou None si le texte n'en est pas un."""
    trouve = _PAIEMENT_RE.search(texte)
    if trouve is None or not (trouve["net"] or trouve["taux"]):
        return None
    montant = _nombre(trouve["montant"])
    taux = _nombre(trouve["taux"]) if trouve["taux"] else None
    return {
        "devise": _DEVISES[trouve["devise"]],
        "brut": montant if taux else None,
        "net": round(montant * (1 - taux / 100), 4) if taux else montant,
        "taux_retenue_pct": taux,
        "date_paiement": datetime.strptime(trouve["date"], "%d/%m/%Y"),
    }


def _meme_paiement(fiche: Fiche, boc: Fiche) -> bool:
    """Vrai si la fiche et l'annonce du BOC portent sur le même paiement, même reporté."""
    if abs(fiche["date_paiement"] - boc["date_paiement"]) <= ECART_PAIEMENT:
        return True
    return fiche["exercice"] == boc["date_paiement"].year - 1 and _proches(fiche["net"], boc["net"])


def _fusionner(fiche: Fiche, boc: Fiche | None) -> Fiche:
    """Complète une fiche avec l'annonce du BOC, sans toucher à un montant lu dans un avis."""
    if boc is None:
        return fiche
    fusion = {**fiche, "boc": boc}
    if (
        fiche.get("origine_montant") == "avis"
        or fiche.get("devise", boc["devise"]) != boc["devise"]
    ):
        return fusion
    champs = ("devise", "brut", "net", "taux_retenue_pct", "date_paiement")
    return {
        **fusion,
        **{c: boc[c] for c in champs},
        "montant_non_verifie": None,
        "origine_montant": "boc",
    }


def _titre_par_emetteur(db: Database) -> dict[str, str]:
    """Nom d'émetteur, tel que la BRVM l'écrit dans ses avis -> ticker le plus fréquent."""
    comptes: dict[str, Counter[str]] = {}
    filtre = {"ticker": {"$ne": None}, "emetteur": {"$ne": None}}
    for avis in db["corporate_events"].find(filtre, {"ticker": 1, "emetteur": 1}):
        comptes.setdefault(avis["emetteur"].upper(), Counter())[avis["ticker"]] += 1
    return {emetteur: titres.most_common(1)[0][0] for emetteur, titres in comptes.items()}


def noter_operations(
    db: Database, operations: list[tuple[str, str]], seance: datetime
) -> list[str]:
    """Range dans ``dividends`` les paiements annoncés par le BOC d'une séance.

    L'annonce la plus récente l'emporte : la BRVM corrige parfois un montant. Un paiement encore
    inconnu du dépôt public crée sa fiche, avec pour exercice l'année qui précède le paiement.

    Returns
    -------
    list[str]
        Annonces de dividende à vérifier à la main : texte non reconnu, émetteur inconnu, ou
        second paiement pour un même exercice.
    """
    collection = db[DIVIDENDES_COLLECTION]
    titres = _titre_par_emetteur(db)
    a_verifier = []
    for emetteur, texte in operations:
        if "dividende" not in texte.lower():
            continue
        paiement, ticker = lire_paiement(texte), titres.get(emetteur.upper())
        if paiement is None or ticker is None:
            a_verifier.append(f"{emetteur} : {texte}")
            continue
        boc = {**paiement, "seance": seance}
        exercice = paiement["date_paiement"].year - 1
        sans_dates = {"_id": 0, "created_at": 0, "updated_at": 0}
        connues = list(collection.find({"ticker": ticker}, sans_dates))
        fiche = next((f for f in connues if _meme_paiement(f, boc)), None)
        if fiche is None:
            if any(f["exercice"] == exercice for f in connues):
                a_verifier.append(f"{emetteur} : {texte}")
                continue
            fiche = {"ticker": ticker, "exercice": exercice}
        connue = fiche.get("boc")
        if isinstance(connue, dict) and connue["seance"] > seance:
            continue
        cle = {"ticker": ticker, "exercice": fiche["exercice"]}
        # Le bulletin répète l'annonce jusqu'au paiement : identique, elle ne modifie pas la fiche.
        repetee = isinstance(connue, dict) and {**connue, "seance": seance} == boc
        ignorer = ("boc",) if repetee else ()
        collection.bulk_write([ecrire(cle, _fusionner(fiche, boc), True, ignorer=ignorer)])
    return a_verifier


def _facteur_ajustement(fiche: Fiche, operations: list[Operation]) -> float:
    """Coefficient qui ramène un montant de l'époque au nombre de titres actuel."""
    jour = (fiche.get("date_detachement") or fiche["date_paiement"]).date()
    facteurs = (o.facteur for o in operations if o.titres != 1 and o.date > jour)
    return round(math.prod(facteurs), 8)


def _derniers_payes(db: Database) -> dict[str, list[dict[str, Any]]]:
    """Dividendes lus dans la colonne « Dernier dividende payé » du BOC, par titre."""
    champs = {"t": "$ticker", "net": "$dernier_dividende_net", "date": "$dernier_dividende_date"}
    groupes = db[MONGO_COLLECTION_MARKET].aggregate(
        [
            {"$match": {"dernier_dividende_net": {"$ne": None}}},
            {"$group": {"_id": champs, "seance": {"$max": "$date"}}},
            {"$sort": {"seance": 1}},
        ]
    )
    payes: dict[str, list[dict[str, Any]]] = {}
    for g in groupes:
        payes.setdefault(g["_id"]["t"], []).append(g["_id"])
    return payes


def ranger_dividendes(db: Database, blob: bytes) -> dict[str, int]:
    """Reconstruit ``dividends`` depuis le dépôt public et ce que le BOC a déjà appris.

    ``confirme`` vaut True si la colonne « Dernier dividende payé » du BOC donne le même net, False
    si elle en donne un autre (gardé dans ``net_boc``), None si aucun BOC collecté n'en parle.
    Les dates incohérentes sont gardées telles quelles et signalées dans ``anomalies_dates``.
    Les montants sont ceux de l'époque : ``facteur_ajustement`` les ramène au titre d'aujourd'hui,
    après les fractionnements et attributions gratuites.

    Returns
    -------
    dict[str, int]
        Nombre de fiches, de fiches avec un brut, confirmées par le BOC, en désaccord avec lui, et
        de fiches aux dates incohérentes.

    Raises
    ------
    RegistreError
        Si le dépôt public a perdu trop de fiches.
    """
    collection = db[DIVIDENDES_COLLECTION]
    collection.create_index([("ticker", ASCENDING), ("exercice", ASCENDING)], unique=True)
    annonces = {
        (d["ticker"], d["exercice"]): d for d in collection.find({"boc": {"$exists": True}})
    }
    lues = lire_fiches(blob)
    verifier_registre(len(lues), collection.count_documents({}))
    fiches = []
    for fiche in lues:
        cle = next(
            (
                c
                for c, d in annonces.items()
                if c[0] == fiche["ticker"] and _meme_paiement(fiche, d["boc"])
            ),
            None,
        )
        fiches.append(_fusionner(fiche, annonces.pop(cle)["boc"] if cle else None))
    # Restent les paiements que seul le BOC connaît.
    connues = {(f["ticker"], f["exercice"]) for f in fiches}
    fiches += [
        _fusionner({"ticker": t, "exercice": e}, d["boc"])
        for (t, e), d in annonces.items()
        if (t, e) not in connues
    ]
    payes = _derniers_payes(db)
    operations = charger_operations(db)
    for fiche in fiches:
        proches = [
            p["net"]
            for p in payes.get(fiche["ticker"], [])
            if abs(p["date"] - fiche["date_paiement"]) <= ECART_PAIEMENT
        ]
        facteur = _facteur_ajustement(fiche, operations.get(fiche["ticker"], []))
        net, net_boc = fiche["net"], proches[-1] if proches else None
        # Après un fractionnement, le BOC divise aussi les anciens dividendes.
        ajuste = net * facteur if net is not None else None
        fiche["net_boc"] = net_boc
        fiche["confirme"] = _proches(net, net_boc) or _proches(ajuste, net_boc) if proches else None
        fiche["anomalies_dates"] = anomalies_dates(fiche)
        fiche["facteur_ajustement"] = facteur

    collection.bulk_write(
        [
            ecrire({"ticker": f["ticker"], "exercice": f["exercice"]}, f, remplacer=True)
            for f in fiches
        ],
        ordered=False,
    )
    garder = {(f["ticker"], f["exercice"]) for f in fiches}
    for d in list(collection.find({}, {"ticker": 1, "exercice": 1})):
        if (d["ticker"], d["exercice"]) not in garder:
            collection.delete_one({"_id": d["_id"]})
    return {
        "fiches": len(fiches),
        "avec_brut": sum(f.get("brut") is not None for f in fiches),
        "confirmees": sum(f["confirme"] is True for f in fiches),
        "en_desaccord": sum(f["confirme"] is False for f in fiches),
        "dates_douteuses": sum(bool(f["anomalies_dates"]) for f in fiches),
    }
