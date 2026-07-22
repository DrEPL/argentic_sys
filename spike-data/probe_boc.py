"""Spike: teste la stabilite du format des Bulletins Officiels de la Cote (BOC) BRVM.

Objectif: determiner si un parseur unique peut extraire les cotations actions
sur toute la profondeur d'archive disponible, ou si le format derive dans le temps.
"""
import io
import re
import sys

import pdfplumber
import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120"}
BASE = "https://www.brvm.org/sites/default/files/boc_{date}{suffix}.pdf"
SUFFIXES = ("_2", "_1", "", "_0", "_3")

# Ligne cotation: SYMBOLE NOM ... nombres. On cible le symbole en tete de ligne.
ROW_RE = re.compile(r"^([A-Z]{3,6})\s+(.+?)\s+([\d\s]+(?:,\d+)?)\s")


def fetch(date: str) -> bytes | None:
    """Telecharge le BOC d'une date (YYYYMMDD), en testant les suffixes connus."""
    for suffix in SUFFIXES:
        url = BASE.format(date=date, suffix=suffix)
        try:
            resp = requests.get(url, timeout=60, headers=HEADERS)
        except requests.RequestException:
            continue
        if resp.status_code == 200 and resp.content[:4] == b"%PDF":
            return resp.content
    return None


def parse(pdf_bytes: bytes) -> dict:
    """Extrait les metriques structurelles d'un BOC."""
    symbols, index_hits, n_tables, n_chars = set(), [], 0, 0
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        n_pages = len(pdf.pages)
        for page in pdf.pages:
            text = page.extract_text() or ""
            n_chars += len(text)
            n_tables += len(page.extract_tables())
            for line in text.splitlines():
                match = ROW_RE.match(line.strip())
                if match:
                    symbols.add(match.group(1))
            for idx in ("BRVM COMPOSITE", "BRVM 30", "BRVM PRESTIGE", "BRVM 10"):
                if idx in text and idx not in index_hits:
                    index_hits.append(idx)
    # Filtre le bruit: les vrais symboles apparaissent dans les tables de cotation
    tickers = {s for s in symbols if 3 <= len(s) <= 6 and not s.isdigit()}
    return {
        "pages": n_pages,
        "chars": n_chars,
        "tables": n_tables,
        "tickers": len(tickers),
        "indices": index_hits,
        "sample": sorted(tickers)[:8],
    }


def main() -> None:
    dates = sys.argv[1:]
    for date in dates:
        blob = fetch(date)
        if blob is None:
            print(f"{date}  ABSENT")
            continue
        try:
            info = parse(blob)
        except Exception as exc:  # noqa: BLE001 - spike: on veut voir l'erreur
            print(f"{date}  PARSE_FAIL {type(exc).__name__}: {exc}")
            continue
        print(
            f"{date}  pages={info['pages']:3d} chars={info['chars']:6d} "
            f"tables={info['tables']:3d} tickers={info['tickers']:3d} "
            f"idx={len(info['indices'])} {info['sample'][:5]}"
        )


if __name__ == "__main__":
    main()
