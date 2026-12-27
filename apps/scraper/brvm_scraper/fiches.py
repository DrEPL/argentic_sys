"""Enrichissement du référentiel `instruments` depuis les fiches sociétés officielles BRVM.

Chaque fiche (``brvm.org/fr/emetteurs/societes-cotees/{slug}``) fournit le **flottant**
(free float), le **nombre d'actions**, le capital social et le secteur — données de
référence requises par le Safety Score (capitalisation flottante, voir docs/spikes).

Les slugs sont découverts via les listes **par pays**, qui paginent côté serveur
(contrairement à la liste générale, en JavaScript). Respecte le Crawl-delay de robots.txt.

Usage : ``python -m brvm_scraper.fiches``
"""

from __future__ import annotations

import argparse
import re
import time
from pathlib import Path

import requests
from pymongo import ASCENDING, MongoClient, UpdateOne

from .config import (
    CRAWL_DELAY_SECONDS,
    HTTP_HEADERS,
    HTTP_TIMEOUT_SECONDS,
    MONGO_DB,
    MONGO_URI,
)

FICHE_URL = "https://www.brvm.org/fr/emetteurs/societes-cotees/{slug}"
FICHE_CACHE = Path("data/fiche_cache")

# Fiches dont le symbole affiché est irrégulier (« BOA CI », « CBI SA »…) et ne correspond
# pas au ticker de cotation : correspondance explicite slug -> ticker.
SLUG_TICKER = {
    "bank-africa-burkina-faso": "BOABF",
    "bank-africa-cote-divoire": "BOAC",
    "bank-africa-mali": "BOAM",
    "coris-bank-international": "CBIBF",
    "ecobank-ci": "ECOC",
    "ecobank-transnational-incorporated-eti": "ETIT",
    "nsia-banque-ci": "NSBC",
    "oragroup-sa": "ORGT",
    "sucrivoire": "SCRC",
}
PAYS = (
    "benin",
    "burkina-faso",
    "cote-divoire",
    "guinee-bissau",
    "mali",
    "niger",
    "senegal",
    "togo",
)
_SLUG_RE = re.compile(r"societes-cotees/([a-z0-9-]+)")


def _plain(html: str) -> str:
    """Version texte de la page (balises retirées, espaces normalisés)."""
    txt = re.sub(r"<[^>]+>", " ", html).replace("\xa0", " ").replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", txt)


def _num(raw: str) -> float:
    return float(raw.replace(" ", "").replace(",", "."))


def parse_fiche(html: str, known_tickers: set[str] | None = None) -> dict:
    """Extrait {ticker, flottant_pct, nombre_actions, capital_social, secteur} d'une fiche.

    Si ``known_tickers`` est fourni, le ticker est validé contre cette liste (évite les
    faux positifs type « BOA » tronqué ou « Consei » de « Conseil »).
    """
    text = _plain(html)

    def grab(pattern: str) -> str | None:
        match = re.search(pattern, text, re.IGNORECASE)
        return match.group(1).strip() if match else None

    if known_tickers:
        ticker = None
        for known in sorted(known_tickers, key=len, reverse=True):
            if re.search(rf"Symbole\s*:?\s*{re.escape(known)}\b", text):
                ticker = known
                break
    else:
        ticker = grab(r"Symbole\s*:?\s*([A-Z]{2,6})")
    flottant = grab(r"FLOTTANT\s+(\d{1,3}(?:[.,]\d+)?)")
    shares = grab(r"Nombre total d.?actions\s*\([^)]*\)\s*(\d[\d ]*\d)")
    capital = grab(r"Capital social[^:]*:\s*(\d[\d ]*\d)")
    secteur = grab(r"Secteur d.?activit.s\s*:?\s*([A-ZÀ-Ý][A-ZÀ-Ý ]*?)\s+[A-Z][a-z]")
    return {
        "ticker": ticker,
        "flottant_pct": _num(flottant) if flottant else None,
        "nombre_actions": int(_num(shares)) if shares else None,
        "capital_social": int(_num(capital)) if capital else None,
        "secteur": secteur,
    }


def discover_slugs(session: requests.Session | None = None) -> list[str]:
    """Énumère les slugs des sociétés via les listes par pays (paginées côté serveur)."""
    sess = session or requests.Session()
    bad = set(PAYS)
    slugs: set[str] = set()
    for pays in PAYS:
        base = f"https://www.brvm.org/fr/pays-societes-cotees/{pays}"
        seen: set[str] = set()
        for page in range(8):
            url = base if page == 0 else f"{base}?page={page}"
            resp = sess.get(url, headers=HTTP_HEADERS, timeout=HTTP_TIMEOUT_SECONDS)
            found = {s for s in _SLUG_RE.findall(resp.text) if s not in bad}
            time.sleep(CRAWL_DELAY_SECONDS)
            if not (found - seen):
                break
            seen |= found
        slugs |= seen
    return sorted(slugs)


def fetch_fiche(slug: str, session: requests.Session | None = None) -> str | None:
    """Récupère le HTML d'une fiche société (cache disque + crawl-delay)."""
    cached = FICHE_CACHE / f"{slug}.html"
    if cached.exists():
        return cached.read_text(encoding="utf-8")
    sess = session or requests.Session()
    try:
        resp = sess.get(
            FICHE_URL.format(slug=slug), headers=HTTP_HEADERS, timeout=HTTP_TIMEOUT_SECONDS
        )
    except requests.RequestException:
        return None
    time.sleep(CRAWL_DELAY_SECONDS)
    if resp.status_code == 200:
        resp.encoding = "utf-8"
        FICHE_CACHE.mkdir(parents=True, exist_ok=True)
        cached.write_text(resp.text, encoding="utf-8")
        return resp.text
    return None


def enrich_instruments(
    uri: str = MONGO_URI, db_name: str = MONGO_DB, verbose: bool = True
) -> dict[str, int]:
    """Découvre les fiches, parse le flottant/actions/secteur et upsert dans `instruments`."""
    session = requests.Session()
    slugs = discover_slugs(session)
    if verbose:
        print(f"{len(slugs)} fiches découvertes.")

    client: MongoClient = MongoClient(uri)
    db = client[db_name]
    known = set(db["market_data"].distinct("ticker"))
    instruments = db["instruments"]
    instruments.create_index([("ticker", ASCENDING)], unique=True)

    ops: list[UpdateOne] = []
    parsed = skipped = 0
    for slug in slugs:
        html = fetch_fiche(slug, session)
        if html is None:
            skipped += 1
            continue
        info = parse_fiche(html, known_tickers=known)
        info["ticker"] = SLUG_TICKER.get(slug) or info["ticker"]
        if not info["ticker"] or info["ticker"] not in known:
            skipped += 1
            if verbose:
                print(f"  {slug}: ticker introuvable", flush=True)
            continue
        info["fiche_slug"] = slug
        payload = {k: v for k, v in info.items() if v is not None}
        ops.append(UpdateOne({"ticker": info["ticker"]}, {"$set": payload}, upsert=True))
        parsed += 1
        if verbose:
            print(
                f"  {info['ticker']:6s} flottant={info['flottant_pct']}% "
                f"actions={info['nombre_actions']}",
                flush=True,
            )

    if ops:
        instruments.bulk_write(ops)
    total = instruments.count_documents({})
    with_float = instruments.count_documents({"flottant_pct": {"$exists": True}})
    have = set(instruments.distinct("ticker", {"flottant_pct": {"$exists": True}}))
    missing = sorted(known - have)
    client.close()
    if verbose:
        print(
            f"\n{parsed} fiches parsées, {skipped} ignorées. "
            f"Instruments : {total} (avec flottant : {with_float}/{len(known)})."
        )
        if missing:
            print(f"Sans flottant ({len(missing)}) : {', '.join(missing)}")
    return {"parsed": parsed, "skipped": skipped, "total": total, "with_float": with_float}


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="brvm-fiches",
        description="Enrichit `instruments` (flottant, actions) depuis les fiches BRVM.",
    ).parse_args(argv)
    enrich_instruments()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
