"""Ingestion des obligations depuis le Bulletin Officiel de la Cote (BOC).

Le tableau des obligations (pages 5 à 9) donne le capital restant dû, les cours, le coupon couru,
le prochain coupon et le mode d'amortissement. Les colonnes sont lues à leur position, car
certaines sont vides. L'échéance, le rendement et la duration sont calculés dans ``rendement.py``.

Usage : ``python -m brvm_scraper.bonds --date 2026-07-16``
"""

from __future__ import annotations

import argparse
import io
import re
from collections.abc import Iterator
from datetime import date, datetime

import pdfplumber
from pdfplumber.page import Page
from pymongo import MongoClient

from .boc import MENTIONS, MOIS, BOCUnavailableError, SiteBRVMError, fetch_boc
from .config import MONGO_DB, MONGO_URI
from .models import Bond
from .rendement import MOIS_PAR_PERIODE, completer
from .storage import MongoStore, ObjectStore

BONDS_COLLECTION = "bonds"
_BOND_CODE = re.compile(r"^[A-Z]{2,8}\.[A-Z0-9]+$")
_TAUX = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
_ANNEES = re.compile(r"(20\d\d)\s*[-–]\s*(20\d\d)\b")
_DATE = re.compile(r"^(\d{1,2})-([a-zéû]+)\.?-(\d{2})$")
_REPERE = re.compile(r"\s*\(\W+\)")  # « (*) » : ex-coupon couru
_CID = re.compile(r"\(cid:(\d+)\)")
# Filets verticaux du tableau, entre le code, le titre, le nominal, les cours précédent, du jour et
# de référence, le volume, la valeur, le coupon couru, la période, le coupon net, son échéance et
# l'amortissement.
_FILETS = (51, 162, 206, 247, 279, 319, 351, 392, 424, 461, 497, 534)
_INTERLIGNE_MAX = 9  # une suite de ligne est 7 points plus bas, la ligne suivante au moins 11
_ECART_LIGNE = 2  # le repère « (*) » est imprimé un peu plus haut que sa ligne
# Intitulés de section, du plus précis au plus général.
_SECTIONS = {
    "SUKUK": "sukuk",
    "FCTC": "fctc",
    "CONVERTIBLES": "convertible",
    "SOUVERAINES": "souveraine",
    "INSTITUTIONS": "institution",
    "ENTREPRISES": "entreprise",
}
_EMETTEURS = {
    "AFHB": "AFINHAB",
    "BABS": "Baobab",
    "CRRH": "AFINHAB",  # nouveau nom de la CRRH-UEMOA depuis juin 2026
    "EOM": "Mali",
    "EOS": "Sénégal",
    "FDFINBF": "Fidelis Finance",
    "NRMC": "Nourmony Holding",
    "PADS": "Port autonome de Dakar",
    "PTRC": "Petro Ivoire",
    "SUKSN": "Sénégal",
    "SUKTG": "Togo",
    "SWAS": "Swami Agri",
    "TPBF": "Burkina Faso",
    "TPBJ": "Bénin",
    "TPCI": "Côte d'Ivoire",
    "TPNE": "Niger",
    "TPTG": "Togo",
}


def _to_float(raw: str) -> float | None:
    cleaned = raw.replace(" ", "").replace("\xa0", "").replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _lire_date(brut: str) -> date | None:
    """« 9-déc.-26 », où le mois est abrégé."""
    m = _DATE.match(brut)
    mois = next((i for i, nom in enumerate(MOIS, 1) if m and nom.startswith(m[2])), None)
    try:
        return date(2000 + int(m[3]), mois, int(m[1])) if m and mois else None
    except ValueError:  # une date fausse ne doit pas bloquer la collecte de la séance
        return None


def _lignes(page: Page) -> Iterator[list[str]]:
    """Lignes de la page, en 13 colonnes. Le titre et la valeur peuvent en occuper deux."""
    lignes: list[list[dict]] = []
    for mot in sorted(page.extract_words(), key=lambda m: m["top"]):
        if not lignes or mot["top"] - lignes[-1][0]["top"] > _ECART_LIGNE:
            lignes.append([])
        lignes[-1].append(mot)
    cellules: list[str] = []
    bas = 0.0
    for mots in lignes:
        haut = mots[0]["top"]
        lues = [""] * (len(_FILETS) + 1)
        for mot in sorted(mots, key=lambda m: m["x0"]):
            colonne = sum((mot["x0"] + mot["x1"]) / 2 > filet for filet in _FILETS)
            # Certains bulletins n'ont pas de table de caractères : seul reste le rang du glyphe,
            # 29 de moins que le code ASCII, et 0 pour une espace.
            texte = _CID.sub(lambda m: chr(max(int(m[1]) + 29, 32)), mot["text"])
            lues[colonne] = f"{lues[colonne]} {texte}".strip()
        suite = haut - bas < _INTERLIGNE_MAX and not lues[0]
        if suite and cellules and _BOND_CODE.match(cellules[0]):
            cellules = [f"{a} {b}".strip() for a, b in zip(cellules, lues, strict=True)]
        else:
            if cellules:
                yield cellules
            cellules = lues
        bas = haut
    if cellules:
        yield cellules


def _parse_bond(cells: list[str], day: date, section: str | None) -> Bond:
    """Construit une fiche obligataire depuis les 13 colonnes d'une ligne."""
    code, brut, nominal, _, jour, reference, volume, valeur, couru, periode, net, coupon, amort = (
        cells
    )
    titre = _REPERE.sub("", brut)
    taux = _TAUX.search(titre)
    annees = _ANNEES.search(titre)
    prefixe = code.split(".")[0]
    return Bond(
        date=day,
        code=code,
        titre=titre,
        type=section,
        emetteur=_EMETTEURS.get(prefixe, prefixe),
        taux_coupon_pct=_to_float(taux[1]) if taux else None,
        maturite=int(annees[2]) if annees else None,
        valeur_nominale=_to_float(nominal),
        cours_reference=_to_float(reference),
        cours_jour=_to_float(jour),
        mention=MENTIONS.get(jour),
        volume=_to_float(volume),
        valeur_transigee=_to_float(valeur),
        coupon_couru=_to_float(couru),
        ex_coupon="(*)" in brut,
        periode=periode if periode in MOIS_PAR_PERIODE else None,
        coupon_net=_to_float(net),
        prochain_coupon=_lire_date(coupon),
        amortissement=amort,
    )


def parse_bonds(pdf_bytes: bytes, day: date) -> list[Bond]:
    """Extrait les fiches obligataires d'un BOC (une par code)."""
    bonds: dict[str, Bond] = {}
    section: str | None = None
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            for cells in _lignes(page):
                if not _BOND_CODE.match(cells[0]):
                    entete = " ".join(cells).upper()
                    section = next((t for mot, t in _SECTIONS.items() if mot in entete), section)
                # Le carnet d'ordres reprend les codes plus loin, sans l'amortissement.
                elif cells[-1] and cells[0] not in bonds:
                    bonds[cells[0]] = _parse_bond(cells, day, section)
    return list(bonds.values())


def ingest_bonds(day: date, store: bool = True) -> list[Bond]:
    """Télécharge le BOC, lit les obligations et (option) les range dans `bonds`."""
    pdf = fetch_boc(day)
    client: MongoClient = MongoClient(MONGO_URI)
    try:
        bonds = completer(client[MONGO_DB], parse_bonds(pdf, day))
    finally:
        client.close()
    if store:
        objects = ObjectStore()
        key = objects.save_boc(day, pdf)
        mongo = MongoStore(collection=BONDS_COLLECTION, key_fields=("code", "date"))
        mongo.save_bonds(bonds, source=objects.source(key))
        mongo.close()
    return bonds


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="brvm-bonds", description="Ingestion des obligations BRVM (BOC) dans `bonds`."
    )
    parser.add_argument(
        "--date", required=True, type=lambda s: datetime.strptime(s, "%Y-%m-%d").date()
    )
    parser.add_argument("--no-store", action="store_true", help="Ne pas écrire en base")
    args = parser.parse_args(argv)
    try:
        bonds = ingest_bonds(args.date, store=not args.no_store)
    except BOCUnavailableError as exc:
        print(f"Erreur : {exc}")
        return 1
    except SiteBRVMError as exc:
        print(f"Site de la BRVM indisponible : {exc}")
        return 1
    calculs = sum(b.rendement_pct is not None for b in bonds)
    print(f"{len(bonds)} obligations au {args.date.isoformat()}, {calculs} avec un rendement.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
