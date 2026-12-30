"""Fondamentaux : comptes annuels, bénéfice par action, PER, nombre de titres, flottant (F01-10).

Le dépôt public relève chaque jour les comptes publiés par SikaFinance. ``ranger_fondamentaux`` en
fait une fiche par titre et par exercice dans ``fundamentals``, et complète ``instruments`` avec le
nombre de titres et le flottant. Deux chiffres du BOC servent de contrôle :

- le PER imprimé pour chaque titre donne le bénéfice par action (BNPA) que la BRVM retient. Pour
  quelques titres, elle se fonde sur les comptes IFRS, et le dépôt public sur les comptes locaux
  (SYSCOHADA) : les deux BNPA sont gardés côte à côte ;
- la capitalisation du marché est, au franc près, la somme des nombres de titres multipliés par les
  cours. Un écart révèle un nombre de titres périmé (``ecart_capitalisation``).

Les ratios du dépôt public (marges, rentabilité, croissance) ne sont pas repris : on les recalcule.

Usage : ``python -m brvm_scraper.fondamentaux``  (relançable)
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database

from .config import MONGO_COLLECTION_MARKET, MONGO_DB, MONGO_URI
from .horodatage import ecrire
from .registre import RegistreError, telecharger_registre, verifier_registre
from .storage import ObjectStore

FONDAMENTAUX_COLLECTION = "fundamentals"
# Montants repris, en millions de FCFA (BNPA en FCFA, ratio de solvabilité en %). Pour une banque,
# ``ca`` est le produit net bancaire. Les quatre derniers n'existent que pour les banques.
CHAMPS = (
    "ca",
    "resultat_net",
    "bnpa",
    "ebit",
    "ebitda",
    "charges_exploitation",
    "capitaux_propres",
    "dette_nette",
    "tresorerie",
    "total_bilan",
    "depots_clientele",
    "credits_clientele",
    "cout_du_risque",
    "ratio_de_solvabilite",
)
# Nombre de titres absent du dépôt public, ou antérieur à une opération sur le capital. À compléter
# quand l'alerte sur la capitalisation arrive.
NOMBRE_TITRES = {
    "BBGC": 50_000_000,  # première cotation, avis 263-2026
    "SAFC": 11_869_750,  # augmentation de capital, avis 220-2026 et 237-2026
    "SNTS": 1_000_000_000,  # fractionnement de 10 pour 1, avis 304-2026
}
# Flottant absent des deux sources : 10 millions de titres vendus au public sur 50 (avis 263-2026).
FLOTTANT = {"BBGC": 20.0}
AGE_FICHE_MAX = timedelta(days=3 * 365)  # au-delà, le flottant d'une fiche BRVM est jugé périmé
ECART_BOC = 0.01  # écart relatif admis avec le BNPA tiré du PER du BOC (arrondi du PER)
ECART_CALCUL = 0.02  # et avec résultat net / nombre de titres (résultat arrondi au million)
AGE_PER_MAX = timedelta(days=30)  # au-delà, le PER du BOC peut porter sur d'anciens comptes
DELAI_OPERATION = timedelta(days=90)  # entre l'avis et l'effet d'une opération sur le capital

Fiche = dict[str, Any]


def _proches(a: float | None, b: float | None, ecart: float) -> bool:
    return a is not None and b is not None and abs(a - b) <= ecart * max(abs(a), abs(b))


def lire_comptes(blob: bytes) -> dict[str, list[Fiche]]:
    """Comptes du dépôt public : ticker -> une fiche par exercice, du plus ancien au plus récent."""
    comptes = {}
    for ticker, societe in json.loads(blob).items():
        if ticker == "_meta":
            continue
        series = societe["series"]
        fiches = [
            {
                "ticker": ticker,
                "exercice": annee,
                **{c: (series.get(c) or {}).get(str(annee)) for c in CHAMPS},
                "releve_le": datetime.fromisoformat(societe["date_source"]),
            }
            for annee in sorted(societe["annees_disponibles"])
        ]
        if publiees := [f for f in fiches if f["resultat_net"] is not None]:
            comptes[ticker] = publiees
    return comptes


def lire_titres(blob: bytes, instruments: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Nombre de titres et flottant (en %) par ticker, pour ``instruments``.

    Le flottant vient de la fiche de la BRVM (``fiches.py``) si elle est récente, sinon du dépôt
    public, qui n'indique ni la date ni l'origine du sien.
    """
    fiches = {i["ticker"]: i for i in instruments}
    titres = {}
    for ticker, societe in json.loads(blob).items():
        if ticker == "_meta":
            continue
        nombre = NOMBRE_TITRES.get(ticker) or societe.get("nb_titres")
        flottant, source = societe.get("flottant"), "depot_public"
        fiche = fiches.get(ticker, {})
        officiel, date_fiche = fiche.get("flottant_fiche_pct"), fiche.get("fiche_date")
        releve = datetime.fromisoformat(societe["date_source"])
        if officiel is not None and date_fiche and releve - date_fiche <= AGE_FICHE_MAX:
            flottant, source = officiel, "fiche_brvm"
        elif flottant is None and ticker in FLOTTANT:
            flottant, source = FLOTTANT[ticker], "avis"
        champs = {
            "nombre_actions": int(nombre) if nombre else None,
            "flottant_pct": flottant,
            "flottant_source": source if flottant is not None else None,
        }
        titres[ticker] = {c: v for c, v in champs.items() if v is not None}
    return titres


def completer_reference(
    fiche: Fiche, nombre: int | None, cours: Fiche | None, boc: Fiche | None
) -> None:
    """Complète le dernier exercice d'un titre, qui sert de référence : BNPA contrôlé et PER.

    Le BNPA publié est remplacé par « résultat net / nombre de titres » s'il manque, ou si le BOC
    donne raison à ce calcul. ``per`` en découle ; ``per_boc`` et ``bnpa_boc`` sont ceux de la BRVM.
    ``confirme`` vaut True si les deux BNPA concordent, False s'ils diffèrent (comptes IFRS, ou
    exercice pas encore pris en compte par la BRVM), None sans PER récent dans le BOC.

    Parameters
    ----------
    cours : dict | None
        Dernière barre d'``ohlcv_daily``.
    boc : dict | None
        Dernière cotation de ``market_data``.
    """
    calcul = fiche["resultat_net"] * 1e6 / nombre if nombre else None
    fiche["per_boc"] = per_boc = boc.get("per") if boc else None
    bnpa_boc = round(boc["cours_reference"] / per_boc, 2) if boc and per_boc else None
    fiche["origine_bnpa"] = "publie"
    if calcul is not None and (
        fiche["bnpa"] is None
        or (
            _proches(bnpa_boc, calcul, ECART_BOC)
            and not _proches(fiche["bnpa"], calcul, ECART_CALCUL)
        )
    ):
        fiche["bnpa"], fiche["origine_bnpa"] = round(calcul, 2), "calcule"
    fiche["bnpa_boc"] = bnpa_boc
    fiche["bnpa_coherent"] = nombre is not None and _proches(fiche["bnpa"], calcul, ECART_CALCUL)
    fiche["confirme"] = _proches(fiche["bnpa"], bnpa_boc, ECART_BOC) if bnpa_boc else None
    fiche["cours"] = cours["close"] if cours else None
    fiche["date_cours"] = cours["date"] if cours else None
    rentable = cours is not None and fiche["bnpa"] is not None and fiche["bnpa"] > 0
    fiche["per"] = round(cours["close"] / fiche["bnpa"], 2) if cours and rentable else None


def ecart_capitalisation(
    db: Database, publiee: float, cours: dict[str, float], seance: datetime
) -> str | None:
    """Compare la capitalisation du BOC à celle que donnent nos nombres de titres.

    Parameters
    ----------
    cours : dict[str, float]
        Cours du bulletin par ticker, y compris le dernier connu des titres suspendus.

    Returns
    -------
    str | None
        Message à envoyer à l'équipe, ou None si le compte est juste au franc près, ou si
        ``instruments`` n'a pas encore de nombre de titres.
    """
    nombres = {i["ticker"]: i.get("nombre_actions") for i in db["instruments"].find()}
    if not any(nombres.values()):
        return None
    if inconnus := sorted(t for t in cours if not nombres.get(t)):
        return f"nombre de titres inconnu : {', '.join(inconnus)}"
    ecart = round(publiee - sum(nombres[t] * c for t, c in cours.items()))
    if ecart == 0:
        return None
    operations = db["corporate_events"].distinct(
        "ticker", {"famille": "capital", "published_at": {"$gte": seance - DELAI_OPERATION}}
    )
    pistes = [
        f"{ecart / cours[t]:+,.0f} titres pour {t}".replace(",", " ")
        for t in sorted(set(operations) & set(cours))
        if ecart % cours[t] == 0
    ]
    message = f"écart de {ecart:+,} FCFA avec la capitalisation du bulletin".replace(",", " ")
    if pistes:
        return f"{message}, explicable par {' ou '.join(pistes)}"
    return f"{message}, nombre de titres à revoir (ou droits de souscription en cours de cotation)"


def ranger_fondamentaux(db: Database, blob: bytes) -> dict[str, Any]:
    """Met ``fundamentals`` et ``instruments`` au niveau du dépôt public.

    La fiche de l'exercice de référence porte ``reference: True``, avec le PER au dernier cours. Un
    exercice que la source ne montre plus reste en base.

    Returns
    -------
    dict
        ``titres`` et ``fiches`` lus, nombre de BNPA confirmés par le BOC (``confirmes``),
        tickers dont le BNPA diffère du BOC (``en_desaccord``) ou sans flottant connu.

    Raises
    ------
    RegistreError
        Si le dépôt public a perdu trop de titres.
    """
    collection = db[FONDAMENTAUX_COLLECTION]
    collection.create_index([("ticker", ASCENDING), ("exercice", ASCENDING)], unique=True)
    comptes = lire_comptes(blob)
    titres = lire_titres(blob, list(db["instruments"].find()))
    verifier_registre(len(comptes), len(collection.distinct("ticker")))
    recent = [("date", DESCENDING)]
    cotations = db[MONGO_COLLECTION_MARKET]
    derniere = cotations.find_one(sort=recent)
    depuis = derniere["date"] - AGE_PER_MAX if derniere else None
    ops = []
    for ticker, fiches in comptes.items():
        completer_reference(
            fiches[-1],
            titres[ticker].get("nombre_actions"),
            db["ohlcv_daily"].find_one({"ticker": ticker}, sort=recent),
            cotations.find_one({"ticker": ticker, "date": {"$gte": depuis}}, sort=recent),
        )
        for fiche in fiches:
            fiche["reference"] = fiche is fiches[-1]
            cle = {"ticker": ticker, "exercice": fiche["exercice"]}
            # La date de relevé et le PER suivent le calendrier et le cours, pas les comptes.
            ops.append(ecrire(cle, fiche, remplacer=True, ignorer=("releve_le", "per")))
    collection.bulk_write(ops, ordered=False)
    db["instruments"].bulk_write(
        [ecrire({"ticker": t}, champs, creer=False) for t, champs in titres.items() if champs],
        ordered=False,
    )
    references = [fiches[-1] for fiches in comptes.values()]
    return {
        "titres": len(comptes),
        "fiches": len(ops),
        "confirmes": sum(f["confirme"] is True for f in references),
        "en_desaccord": sorted(f["ticker"] for f in references if f["confirme"] is False),
        "sans_flottant": sorted(t for t, champs in titres.items() if "flottant_pct" not in champs),
    }


def mettre_a_jour(db: Database, objets: ObjectStore) -> dict[str, Any]:
    """Télécharge les fondamentaux du dépôt public et les range (voir ``ranger_fondamentaux``)."""
    return ranger_fondamentaux(db, telecharger_registre(objets, "fundamentals.json"))


def main() -> int:
    client: MongoClient = MongoClient(MONGO_URI)
    try:
        bilan = mettre_a_jour(client[MONGO_DB], ObjectStore())
    except RegistreError as exc:
        print(f"Fondamentaux non mis à jour : {exc}.")
        return 1
    finally:
        client.close()
    print(json.dumps(bilan, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
