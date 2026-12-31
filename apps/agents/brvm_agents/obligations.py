"""Note de risque des obligations, agent Risk Manager (CDC §4.3.2).

Une seule question : quel est le risque que l'émetteur ne rembourse pas ? La note va de 0 à 100
(100 = plus sûr), en trois temps :

- le niveau de l'émetteur, d'après les notes des agences (``notations``) ;
- la vie moyenne, c'est-à-dire le temps moyen avant que le capital soit rendu ;
- la part de défauts observée par S&P pour ce niveau et cette durée, convertie en note.

Les échanges et la sensibilité aux taux sont rangés à côté, sans compter dans la note. Une
obligation sans note d'agence n'est pas notée : ``motif`` dit pourquoi.

Usage : ``python -m brvm_agents.obligations [--tout]``
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
from brvm_scraper.horodatage import ecrire
from brvm_scraper.models import Bond
from brvm_scraper.rendement import JOURS_MIN, echeancier
from pymongo import ASCENDING, MongoClient
from pymongo.database import Database

from .config import MONGO_DB, MONGO_URI

COLLECTION = "bond_scores"

# Échelle de S&P et Fitch, du plus sûr au moins sûr, puis celle de Moody's, cran par cran.
NIVEAUX = (
    *("AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-"),
    *("B+", "B", "B-", "CCC+", "CCC", "CCC-", "CC", "D"),
)
_MOODYS = (
    *("Aaa", "Aa1", "Aa2", "Aa3", "A1", "A2", "A3", "Baa1", "Baa2", "Baa3", "Ba1", "Ba2", "Ba3"),
    *("B1", "B2", "B3", "Caa1", "Caa2", "Caa3", "Ca", "C"),
)
_CAS_LIMITES = {"C": "CC", "SD": "D", "RD": "D"}  # SD, RD : défaut sur une partie de la dette
INTERNATIONALES = ("S&P", "Moody's", "Fitch")
# Une note régionale (Bloomfield, GCR, WARA) compare des émetteurs de l'UEMOA entre eux. Aucune
# table officielle ne la relie aux notes internationales : équivalences choisies, voir DECISIONS.md.
REGIONALES = {
    "AAA": "BB",
    "AA": "BB-",
    "A": "B+",
    "BBB": "B",
    "BB": "B-",
    "B": "CCC+",
    "CCC": "CCC-",
    "CC": "CC",
    "C": "CC",
    "D": "D",
}
CRANS_AU_DESSUS_DE_L_ETAT = 2  # règle de Moody's pour les sociétés

# Part des États en défaut (%) après 1, 3, 5 et 10 ans, sur leur dette en monnaie locale, de 1993 à
# 2024 (S&P, étude annuelle des défauts souverains, publiée le 24/03/2025).
DUREES = (0, 1, 3, 5, 10)
DEFAUTS = {
    "BBB": (0, 0.00, 0.82, 1.28, 2.65),
    "BB": (0, 0.42, 1.30, 2.04, 5.82),
    "B": (0, 1.59, 5.02, 8.35, 16.68),
    "CCC": (0, 13.19, 24.20, 33.08, 42.18),
}
DEFAUT_MIN = 0.01  # %, pour pouvoir passer d'un niveau à l'autre en proportion
RISQUE_MIN, RISQUE_MAX = 0.1, 40.0  # % : 100 et 0 points, échelle logarithmique
AGE_NOTE_MAX = timedelta(days=2 * 365)

# État dont dépend chaque émetteur noté dans la région. Un nouvel émetteur est à ajouter ici.
ETATS = {
    "Baobab": "Sénégal",
    "ECOC": "Côte d'Ivoire",
    "Fidelis Finance": "Burkina Faso",
    "Nourmony Holding": "Côte d'Ivoire",
    "ORGT": "Togo",
    "Petro Ivoire": "Côte d'Ivoire",
    "Port autonome de Dakar": "Sénégal",
    "SCRC": "Côte d'Ivoire",
    "SNTS": "Sénégal",
    # Fonds de titrisation, dont l'émetteur est le début du code.
    "FEPTC": "Côte d'Ivoire",
    "FNSBC": "Côte d'Ivoire",
    "FSNLC": "Sénégal",
    "FSNTS": "Sénégal",
    "FTIMC": "Côte d'Ivoire",
}
INSTITUTIONS = {"AFINHAB", "BIDC", "FAGACE"}  # ne dépendent d'aucun État en particulier
GARANTS = {"SWAS.O1": "FAGACE"}  # garanties qui couvrent tout le capital et tous les intérêts

Fiche = dict[str, Any]


def _rang(note: Fiche) -> int:
    """Rang d'une note d'agence dans ``NIVEAUX``."""
    lettres = note["long_terme"]
    if note["agence"] not in INTERNATIONALES:
        return NIVEAUX.index(REGIONALES[lettres.rstrip("+-")])
    if note["agence"] == "Moody's":
        return _MOODYS.index(lettres)
    return NIVEAUX.index(_CAS_LIMITES.get(lettres, lettres))


def retenir(notes: list[Fiche], seance: datetime) -> list[Fiche]:
    """Notes à prendre en compte : la dernière de chaque agence, une seule famille d'agences.

    La note en monnaie locale passe avant celle en devises, et les agences internationales passent
    avant les régionales. Une note de plus de deux ans ne sert que s'il n'y en a pas d'autre.
    """
    internationales = [n for n in notes if n["agence"] in INTERNATIONALES]
    dernieres = {}
    for note in sorted(internationales or notes, key=lambda n: n["date"]):
        connue = dernieres.get(note["agence"])
        if connue is None or note["echelle"] != "devises" or connue["echelle"] == "devises":
            dernieres[note["agence"]] = note
    retenues = list(dernieres.values())
    return [n for n in retenues if seance - n["date"] <= AGE_NOTE_MAX] or retenues


def _rang_median(notes: list[Fiche]) -> int:
    """Rang du milieu ; avec un nombre pair de notes, la moins bonne des deux du milieu."""
    return sorted(map(_rang, notes))[len(notes) // 2]


def niveau(
    emetteur: str, notes: dict[str, list[Fiche]], retenues: list[Fiche], seance: datetime
) -> str | None:
    """Niveau retenu, sur l'échelle de S&P. None si l'État d'un émetteur régional est inconnu."""
    rang = _rang_median(retenues)
    if retenues[0]["agence"] in INTERNATIONALES or emetteur in INSTITUTIONS:
        return NIVEAUX[rang]
    etat = notes.get(ETATS.get(emetteur, ""))
    if not etat:
        return None
    plafond = _rang_median(retenir(etat, seance)) - CRANS_AU_DESSUS_DE_L_ETAT
    return NIVEAUX[max(rang, plafond)]


def risque_defaut(niveau: str, annees: float) -> float:
    """Risque de défaut (%) d'un niveau sur une durée.

    S&P donne une valeur par lettre : les crans intermédiaires sont placés en proportion. Au-dessus
    de BBB, la valeur de BBB est gardée. Sous CCC, la pente entre B et CCC est prolongée.
    """
    if niveau == "D":
        return 100.0
    parts = [max(float(np.interp(annees, DUREES, d)), DEFAUT_MIN) for d in DEFAUTS.values()]
    rangs = [NIVEAUX.index(n) for n in DEFAUTS]
    logs, rang = np.log(parts), NIVEAUX.index(niveau)
    log = float(np.interp(rang, rangs, logs))
    if rang > rangs[-1]:
        log += (logs[-1] - logs[-2]) / (rangs[-1] - rangs[-2]) * (rang - rangs[-1])
    return min(float(np.exp(log)), 100.0)


def convertir(risque: float) -> float:
    """Note sur 100 d'un risque de défaut en %."""
    borne = min(max(risque, RISQUE_MIN), RISQUE_MAX)
    return 100 * float(np.log(RISQUE_MAX / borne) / np.log(RISQUE_MAX / RISQUE_MIN))


def vie_moyenne(bond: Bond, fin: date) -> float:
    """Temps moyen, en années, avant que le capital soit rendu, d'après l'échéancier."""
    versements = echeancier(bond, fin) or [(fin, 0.0, 1.0)]
    capital = sum(rendu for _, _, rendu in versements)
    return sum(max((j - bond.date).days, 0) * r for j, _, r in versements) / capital / 365


def noter(bond: Bond, notes: dict[str, list[Fiche]], seance: datetime) -> Fiche:
    """Note d'une obligation et son détail, ou le ``motif`` pour lequel elle n'en a pas.

    Parameters
    ----------
    notes : dict
        Notes d'agence connues à la séance, par émetteur, garant ou code d'obligation.
    """
    fiche: Fiche = {"note": None, "motif": None}
    if bond.echeance is None:
        return fiche | {"motif": "echeance_inconnue"}
    if (bond.echeance - bond.date).days < JOURS_MIN:
        return fiche | {"motif": "proche_echeance"}
    emetteur = bond.emetteur or ""
    # La note de l'obligation elle-même passe avant celle de son garant ou de son émetteur.
    sources = {
        "obligation": bond.code,
        "garant": GARANTS.get(bond.code, ""),
        "emetteur": emetteur,
    }
    origine = next((o for o, cle in sources.items() if notes.get(cle)), None)
    if origine is None:
        return fiche | {"motif": "sans_note_agence"}
    cle = sources[origine]
    retenues = retenir(notes[cle], seance)
    retenu = niveau(cle if origine == "garant" else emetteur, notes, retenues, seance)
    if retenu is None:
        return fiche | {"motif": "etat_inconnu"}
    annees = vie_moyenne(bond, bond.echeance)
    risque = risque_defaut(retenu, annees)
    recente = max(n["date"] for n in retenues)
    return fiche | {
        "note": round(convertir(risque), 1),
        "risque_defaut_pct": round(risque, 2),
        "vie_moyenne": round(annees, 2),
        "niveau": retenu,
        "origine": origine,
        "agences": [
            {champ: n[champ] for champ in ("agence", "echelle", "long_terme", "date")}
            for n in sorted(retenues, key=lambda n: n["agence"])
        ],
        "note_ancienne": seance - recente > AGE_NOTE_MAX,
    }


def _echanges(db: Database, seance: datetime) -> dict[str, Fiche]:
    """Sur un an, par obligation : séances suivies et séances avec au moins un échange."""
    periode = {"date": {"$gt": seance - timedelta(days=365), "$lte": seance}}
    echange = {"$cond": [{"$gt": ["$volume", 0]}, 1, 0]}
    comptes = db["bonds"].aggregate(
        [
            {"$match": periode},
            {
                "$group": {
                    "_id": "$code",
                    "seances_suivies": {"$sum": 1},
                    "seances_echangees": {"$sum": echange},
                }
            },
        ]
    )
    return {c.pop("_id"): c for c in comptes}


def noter_et_stocker(db: Database, seance: datetime) -> list[Fiche]:
    """Note les obligations d'une séance et les range dans ``bond_scores`` (clé code + date).

    Retourne les fiches de la plus sûre à la moins sûre. Celles dont la note d'agence a plus de
    deux ans viennent ensuite, puis celles qui n'ont pas de note.
    """
    notes: dict[str, list[Fiche]] = defaultdict(list)
    for note in db["notations"].find({"date": {"$lte": seance}, "long_terme": {"$ne": None}}):
        notes[note["emetteur"]].append(note)
    echanges = _echanges(db, seance)
    fiches = []
    for doc in db["bonds"].find({"date": seance}):
        bond = Bond(**doc)
        commun = {
            "code": bond.code,
            "date": seance,
            "type": bond.type,
            "emetteur": bond.emetteur,
            "echeance": doc.get("echeance"),
            "sensibilite_taux": bond.duration_modifiee,
        }
        fiches.append(commun | echanges[bond.code] | noter(bond, notes, seance))
    collection = db[COLLECTION]
    collection.create_index([("code", ASCENDING), ("date", ASCENDING)], unique=True)
    if fiches:
        collection.bulk_write(
            [
                ecrire({champ: f[champ] for champ in ("code", "date")}, f, remplacer=True)
                for f in fiches
            ]
        )
    collection.delete_many({"date": seance, "code": {"$nin": [f["code"] for f in fiches]}})
    return sorted(
        fiches,
        key=lambda f: (
            f["note"] is None,
            f.get("note_ancienne", False),
            -(f["note"] or 0),
            f.get("risque_defaut_pct", 0),
            f["code"],
        ),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="brvm-obligations",
        description="Note le risque des obligations à la dernière séance connue.",
    )
    parser.add_argument(
        "--tout",
        action="store_true",
        help="Refaire toutes les séances (nouvelle note d'agence ou méthode modifiée)",
    )
    args = parser.parse_args(argv)

    client: MongoClient = MongoClient(MONGO_URI)
    db = client[MONGO_DB]
    seances = sorted(db["bonds"].distinct("date"), reverse=not args.tout)
    fiches: list[Fiche] = []
    for seance in seances if args.tout else seances[:1]:
        fiches = noter_et_stocker(db, seance)
        notees = sum(f["note"] is not None for f in fiches)
        print(f"Séance du {seance:%d/%m/%Y} : {notees} obligations notées sur {len(fiches)}.")
    client.close()

    print("\nDe la plus sûre à la moins sûre :")
    for f in fiches:
        debut = f"{f['code']:10s} {f['emetteur'] or '':24s}"
        if f["note"] is None:
            print(f"      -        {debut} {f['motif']}")
            continue
        ancienne = "  note d'agence ancienne" if f["note_ancienne"] else ""
        print(
            f"  {f['note']:5.1f}/100  {debut} {f['niveau']:4s}  {f['echeance']:%d/%m/%Y}  "
            f"risque de défaut {f['risque_defaut_pct']:5.2f} %{ancienne}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
