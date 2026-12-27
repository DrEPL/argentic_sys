"""Ingestion des obligations depuis le Bulletin Officiel de la Cote (BOC).

Le BOC détaille les obligations (pages ~4-8) : code, titre (taux + échéance), valeur
nominale, période de coupon, prochain détachement, amortissement. On segmente les colonnes
par coordonnées (comme les actions) car certaines sont vides (obligations non cotées).
La duration se calcule ensuite depuis ces champs ; le rating vient d'ailleurs (DECISIONS.md).

Usage : ``python -m brvm_scraper.bonds --date 2026-07-16``
"""

from __future__ import annotations

import argparse
import io
import re
from datetime import date, datetime

import pdfplumber

from .boc import BOCUnavailableError, SiteBRVMError, _group_cells, fetch_boc
from .models import Bond
from .storage import MongoStore, ObjectStore

BONDS_COLLECTION = "bonds"
_BOND_CODE = re.compile(r"^[A-Z]{2,6}\.[A-Z0-9]+$")
_YEAR_RANGE = re.compile(r"\d{4}-\s?\d{4}")
_DATE = re.compile(r"^\d{1,2}-.+-\d{2,4}$")
_SECTIONS = {
    "SOUVERAINES": "souveraine",
    "CLASSIQUES": "classique",
    "ENTREPRISES": "entreprise",
    "FCTC": "fctc",
}


def _to_float(raw: str) -> float | None:
    cleaned = raw.replace(" ", "").replace("\xa0", "").replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_bond(cells: list[str], day: date, section: str | None) -> Bond | None:
    """Construit une fiche obligataire depuis les cellules d'une ligne."""
    if len(cells) < 3 or not _BOND_CODE.match(cells[0]):
        return None
    titre = cells[1]
    rng = _YEAR_RANGE.search(titre)
    maturite = int(rng.group(0).split("-")[1].strip()) if rng else None
    taux = re.search(r"(\d+[,.]\d+)\s*%", titre)
    rest = cells[2:]
    periode = next((c for c in rest if c in ("A", "S", "T")), None)
    prochain = next((c for c in rest if _DATE.match(c)), None)
    amort = rest[-1] if rest and rest[-1].startswith("AC") else None
    return Bond(
        date=day,
        code=cells[0],
        titre=titre,
        type=section,
        taux_coupon_pct=_to_float(taux.group(1)) if taux else None,
        maturite=maturite,
        valeur_nominale=_to_float(rest[0]) if rest else None,
        periode=periode,
        prochain_coupon=prochain,
        amortissement=amort,
    )


def parse_bonds(pdf_bytes: bytes, day: date) -> list[Bond]:
    """Extrait les fiches obligataires d'un BOC (déduplique par code)."""
    bonds: list[Bond] = []
    seen: set[str] = set()
    section: str | None = None
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            lines: dict[int, list[dict]] = {}
            for word in page.extract_words():
                lines.setdefault(round(word["top"] / 3), []).append(word)
            for key in sorted(lines):
                cells = _group_cells(sorted(lines[key], key=lambda w: w["x0"]))
                if not cells:
                    continue
                if not _BOND_CODE.match(cells[0]):
                    header = " ".join(cells).upper()
                    for keyword, typ in _SECTIONS.items():
                        if keyword in header:
                            section = typ
                    continue
                bond = _parse_bond(cells, day, section)
                if bond is not None and bond.code not in seen:
                    seen.add(bond.code)
                    bonds.append(bond)
    return bonds


def ingest_bonds(day: date, store: bool = True) -> dict[str, int]:
    """Télécharge le BOC, parse les obligations et (option) les range dans `bonds`."""
    pdf = fetch_boc(day)
    bonds = parse_bonds(pdf, day)
    result = {"bonds": len(bonds)}
    if store:
        objects = ObjectStore()
        key = objects.save_boc(day, pdf)
        mongo = MongoStore(collection=BONDS_COLLECTION, key_fields=("code", "date"))
        mongo.save_bonds(bonds, source=objects.source(key))
        result["total"] = mongo.count()
        mongo.close()
    return result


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
        res = ingest_bonds(args.date, store=not args.no_store)
    except BOCUnavailableError as exc:
        print(f"Erreur : {exc}")
        return 1
    except SiteBRVMError as exc:
        print(f"Site de la BRVM indisponible : {exc}")
        return 1
    print(f"{res['bonds']} obligations extraites pour {args.date.isoformat()}.")
    if "total" in res:
        print(f"Total collection bonds : {res['total']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
