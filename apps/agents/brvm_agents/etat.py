"""État des données (CDC F01-12) : date et couverture de chaque jeu, collection ``data_status``.

Le batch le contrôle à la fin de chaque passage. Un jeu est ``en_retard`` si ses données ou sa mise
à jour datent trop, ``incomplet`` si sa couverture passe sous son seuil, ``a_jour`` sinon. L'équipe
reçoit une alerte quand l'état d'un jeu se dégrade.

Usage : ``python -m brvm_agents.etat``  (contrôle et affiche l'état)
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any, NamedTuple

from brvm_scraper.boc import INDICES
from brvm_scraper.statuts import titres_cotes
from pymongo import DESCENDING, MongoClient
from pymongo.database import Database

from .config import MONGO_DB, MONGO_URI
from .fiabilite import dividendes_non_confirmes

COLLECTION = "data_status"
MISE_A_JOUR_MAX = timedelta(days=3)  # sans mise à jour réussie d'une donnée de référence
MANQUANTS_MAX = 10  # nombre de codes cités dans une alerte


class Jeu(NamedTuple):
    """Un jeu de données et ses limites."""

    libelle: str
    etape: str | None = None  # étape du batch qui le met à jour ; None : rempli à chaque séance
    age_max: int | None = None  # jours depuis la donnée la plus récente
    couverture_min: float = 0.9


class Mesure(NamedTuple):
    donnees_au: datetime | None
    attendus: set[str] | None = None  # None : la couverture n'a pas de sens
    presents: set[str] = set()


JEUX = {
    "cotations": Jeu("cotations du bulletin", age_max=7),
    "historique": Jeu("historique des cours"),
    "indices": Jeu("indices", couverture_min=1),
    "obligations": Jeu("obligations"),
    "indicateurs": Jeu("indicateurs techniques"),
    "fiabilite": Jeu("scores de fiabilité"),
    "volatilite": Jeu("prévisions de volatilité"),
    "safety_score": Jeu("Safety Score"),
    "risque_obligations": Jeu("notes de risque des obligations"),
    "avis": Jeu("avis officiels", "avis et dividendes", age_max=21),
    "dividendes": Jeu("dividendes", "avis et dividendes"),
    "notations": Jeu("notations", "notations", couverture_min=0),  # révisées avec retard
    "fondamentaux": Jeu("fondamentaux", "fondamentaux"),
    "dollar": Jeu("cours du dollar", "cours du dollar", age_max=7),
}
# Jeux remplis à chaque séance : collection et filtre. Ils couvrent les titres cotés.
PAR_SEANCE: dict[str, tuple[str, dict[str, Any]]] = {
    "cotations": ("market_data", {}),
    "historique": ("ohlcv_daily", {}),
    "indicateurs": ("indicators", {}),
    "fiabilite": ("data_quality", {"score": {"$exists": True}}),
    "volatilite": ("predictions", {}),
    "safety_score": ("risk_scores", {}),
}


def _au(db: Database, collection: str, champ: str = "date", **filtre: Any) -> datetime | None:
    """Date la plus récente d'une collection."""
    doc = db[collection].find_one({champ: {"$ne": None}, **filtre}, sort=[(champ, DESCENDING)])
    return doc[champ] if doc else None


def mesurer(db: Database, jour: datetime) -> dict[str, Mesure]:
    """Date et couverture de chaque jeu, au jour ``jour``."""
    titres = titres_cotes(db, _au(db, "market_data"))
    mesures = {}
    for nom, (collection, filtre) in PAR_SEANCE.items():
        date = _au(db, collection, **filtre)
        lus = set(db[collection].distinct("ticker", {"date": date, **filtre}))
        mesures[nom] = Mesure(date, titres, lus)

    date = _au(db, "indices_daily")
    lus = set(db["indices_daily"].distinct("ticker", {"date": date}))
    mesures["indices"] = Mesure(date, set(INDICES), lus)

    date = _au(db, "bonds")
    bonds = list(db["bonds"].find({"date": date}))
    datees = {b["code"] for b in bonds if b.get("echeance")}
    mesures["obligations"] = Mesure(date, {b["code"] for b in bonds}, datees)

    mesures["avis"] = Mesure(_au(db, "corporate_events", "published_at"))
    mesures["dollar"] = Mesure(_au(db, "exchange_rates"))

    # Un titre est couvert si son dernier dividende payé est confirmé.
    payes = {"date_paiement": {"$lte": jour}}
    payeurs = set(db["dividends"].distinct("ticker", payes))
    date = _au(db, "dividends", "date_paiement", date_paiement={"$lte": jour})
    mesures["dividendes"] = Mesure(date, payeurs, payeurs - dividendes_non_confirmes(db, jour))

    # Près de son échéance, une obligation n'a plus à être notée.
    date = _au(db, "bond_scores")
    scores = list(db["bond_scores"].find({"date": date, "motif": {"$ne": "proche_echeance"}}))
    notees = {s["code"] for s in scores if s["note"] is not None}
    mesures["risque_obligations"] = Mesure(date, {s["code"] for s in scores}, notees)

    # Un émetteur est couvert si l'une de ses notes, ou celle de son obligation, est encore valable.
    # Les fonds (FCTC) sont suivis avec les notes de risque.
    emprunts = [b for b in bonds if b["type"] != "fctc" and b.get("emetteur")]
    valables = {"$or": [{"fin_validite": None}, {"fin_validite": {"$gte": jour}}]}
    notes = set(db["notations"].distinct("emetteur", valables))
    couverts = {b["emetteur"] for b in emprunts if notes & {b["emetteur"], b["code"]}}
    mesures["notations"] = Mesure(_au(db, "notations"), {b["emetteur"] for b in emprunts}, couverts)

    # Les comptes d'un exercice sont attendus à partir du mois de juillet suivant.
    exercice = jour.year - (1 if jour.month >= 7 else 2)
    comptes = set(db["fundamentals"].distinct("ticker", {"exercice": {"$gte": exercice}}))
    complets = {"nombre_actions": {"$ne": None}, "flottant_pct": {"$ne": None}}
    comptes &= set(db["instruments"].distinct("ticker", complets))
    mesures["fondamentaux"] = Mesure(_au(db, "fundamentals", "releve_le"), titres, comptes)
    return mesures


def _statut(jeu: Jeu, etat: dict[str, Any], jour: datetime, seance: datetime | None) -> str:
    date, maj = etat["donnees_au"], etat["mis_a_jour"]
    if (
        date is None
        or (jeu.age_max is not None and jour - date > timedelta(days=jeu.age_max))
        or (jeu.etape is None and seance is not None and date < seance)
        or (jeu.etape is not None and maj is not None and jour - maj > MISE_A_JOUR_MAX)
    ):
        return "en_retard"
    attendus = etat["attendus"]
    if attendus is not None and etat["presents"] < jeu.couverture_min * attendus:
        return "incomplet"
    return "a_jour"


def _message(jeu: Jeu, etat: dict[str, Any]) -> str:
    if etat["statut"] == "en_retard":
        dates = [("données au", etat["donnees_au"]), ("mise à jour le", etat["mis_a_jour"])]
        connues = [f"{texte} {date:%d/%m/%Y}" for texte, date in dates if date]
        return f"{jeu.libelle} en retard : {', '.join(connues) or 'aucune donnée'}"
    codes = etat["manquants"]
    suite = ", ..." if len(codes) > MANQUANTS_MAX else ""
    return (
        f"{jeu.libelle} : {etat['presents']} sur {etat['attendus']}, "
        f"manquent {', '.join(codes[:MANQUANTS_MAX])}{suite}"
    )


def controler(db: Database, jour: datetime, reussies: Iterable[str] = ()) -> list[str]:
    """Range l'état de chaque jeu dans ``data_status``.

    ``reussies`` : étapes de mise à jour des données de référence qui viennent d'aboutir.

    Returns
    -------
    list[str]
        Un message par jeu dont l'état vient de se dégrader.
    """
    collection = db[COLLECTION]
    avant = {d["_id"]: d for d in collection.find()}
    reussies = set(reussies)
    mesures = mesurer(db, jour)
    seance = mesures["cotations"].donnees_au
    messages = []
    for nom, jeu in JEUX.items():
        date, attendus, presents = mesures[nom]
        connu = avant.get(nom, {})
        if jeu.etape is None:
            passage = db["batch_runs"].find_one({"_id": f"{date:%Y-%m-%d}"}) if date else None
            maj = passage["maj"] if passage else None
        else:
            maj = datetime.now(UTC) if jeu.etape in reussies else connu.get("mis_a_jour")
        etat: dict[str, Any] = {
            "donnees_au": date,
            "mis_a_jour": maj.replace(tzinfo=None) if maj else None,
            "attendus": None if attendus is None else len(attendus),
            "presents": None if attendus is None else len(attendus & presents),
            "manquants": sorted((attendus or set()) - presents),
            "controle": jour,
        }
        etat["statut"] = _statut(jeu, etat, jour, seance)
        if etat["statut"] not in ("a_jour", connu.get("statut")):
            messages.append(_message(jeu, etat))
        collection.update_one({"_id": nom}, {"$set": etat}, upsert=True)
    return messages


def main() -> int:
    client: MongoClient = MongoClient(MONGO_URI)
    db = client[MONGO_DB]
    maintenant = datetime.now(UTC).replace(tzinfo=None)
    controler(db, datetime(maintenant.year, maintenant.month, maintenant.day))
    etats = {d["_id"]: d for d in db[COLLECTION].find()}
    for nom, jeu in JEUX.items():
        e = etats[nom]
        date = f"{e['donnees_au']:%d/%m/%Y}" if e["donnees_au"] else "aucune"
        part = "" if e["attendus"] is None else f"{e['presents']}/{e['attendus']}"
        manquants = ", ".join(e["manquants"])
        print(f"{jeu.libelle:24} {date:10} {part:>8}  {e['statut']:9}  {manquants}")
    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
