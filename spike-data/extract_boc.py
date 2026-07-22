"""Spike: extracteur de cotations actions depuis les Bulletins Officiels de la Cote (BRVM).

Le BOC utilise l'espace a la fois comme separateur de milliers ("15 930") et comme
separateur de colonnes, ce qui rend le parsing textuel ambigu. On segmente donc les
colonnes sur les coordonnees x des mots: l'ecart intra-nombre est ~2pt, l'ecart
inter-colonnes ~10pt.

Respecte le Crawl-delay: 10 declare dans robots.txt de brvm.org.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
import sys
import time
from pathlib import Path

import pdfplumber
import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120"}
BASE = "https://www.brvm.org/sites/default/files/boc_{date}{suffix}.pdf"
SUFFIXES = ("_2", "_1", "", "_0", "_3")
CRAWL_DELAY = 10  # impose par robots.txt

CACHE = Path("out/pdf_cache")
COL_GAP = 5.0  # pt: au-dela, on change de colonne
TICKER = re.compile(r"^[A-Z]{2,6}$")
NUMERIC = re.compile(r"^-?[\d.,]+$")

FIELDS = (
    "cours_precedent", "ouverture", "cloture", "variation_jour_pct",
    "volume", "valeur_transigee", "cours_reference", "variation_annee_pct",
)


def to_num(raw: str) -> float | None:
    """Convertit un nombre au format francais ('15 930' / '0,44 %') en float."""
    cleaned = raw.replace("%", "").replace(" ", "").replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def group_cells(words: list[dict]) -> list[str]:
    """Regroupe les mots d'une ligne en cellules selon l'ecart horizontal."""
    cells, current, prev_x1 = [], [], None
    for word in words:
        if prev_x1 is not None and (word["x0"] - prev_x1) > COL_GAP:
            cells.append(" ".join(current))
            current = []
        current.append(word["text"])
        prev_x1 = word["x1"]
    if current:
        cells.append(" ".join(current))
    return cells


def parse_line(cells: list[str]) -> dict | None:
    """Transforme une ligne de cellules en cotation, ou None si ce n'est pas une cotation."""
    if len(cells) < 10 or not TICKER.match(cells[0]):
        return None
    # cells: [ticker, nom, prec, ouv, clot, var%, '%', vol, valeur, ref, varAn, '%', ...]
    values = [c for c in cells[2:] if c.strip() != "%"]
    nums = [to_num(v) for v in values[:8]]
    if len(nums) < 8 or any(n is None for n in nums):
        return None
    return {"ticker": cells[0], "nom": cells[1], **dict(zip(FIELDS, nums))}


def fetch(date: dt.date) -> bytes | None:
    """Recupere le BOC d'une date, avec cache disque pour ne pas re-solliciter le site."""
    stamp = f"{date:%Y%m%d}"
    cached = CACHE / f"{stamp}.pdf"
    if cached.exists():
        return cached.read_bytes()
    for suffix in SUFFIXES:
        try:
            resp = requests.get(BASE.format(date=stamp, suffix=suffix), timeout=60, headers=HEADERS)
        except requests.RequestException:
            time.sleep(CRAWL_DELAY)
            continue
        time.sleep(CRAWL_DELAY)
        if resp.status_code == 200 and resp.content[:4] == b"%PDF":
            CACHE.mkdir(parents=True, exist_ok=True)
            cached.write_bytes(resp.content)
            return resp.content
    return None


def extract(pdf_bytes: bytes, date: dt.date) -> list[dict]:
    """Extrait toutes les lignes de cotation actions d'un BOC."""
    rows, seen = [], set()
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            words = page.extract_words()
            lines: dict[float, list[dict]] = {}
            for word in words:
                key = round(word["top"] / 3)  # tolerance de ligne
                lines.setdefault(key, []).append(word)
            for key in sorted(lines):
                row = parse_line(group_cells(sorted(lines[key], key=lambda w: w["x0"])))
                if row and row["ticker"] not in seen:
                    seen.add(row["ticker"])
                    rows.append({"date": date.isoformat(), **row})
    return rows


def main() -> None:
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    end = dt.date(2026, 7, 21)
    all_rows: list[dict] = []
    found = missing = 0

    for offset in range(days):
        day = end - dt.timedelta(days=offset)
        if day.weekday() > 4:  # BRVM: pas de seance le week-end
            continue
        blob = fetch(day)
        if blob is None:
            missing += 1
            print(f"  {day}  ABSENT", flush=True)
            continue
        rows = extract(blob, day)
        found += 1
        all_rows.extend(rows)
        print(f"  {day}  {len(rows):3d} titres", flush=True)

    out = Path("out/brvm_actions_30j.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    if all_rows:
        with out.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(all_rows[0].keys()))
            writer.writeheader()
            writer.writerows(all_rows)

    tickers = {r["ticker"] for r in all_rows}
    print(f"\nSeances trouvees: {found} | absentes: {missing}")
    print(f"Lignes: {len(all_rows)} | tickers distincts: {len(tickers)}")
    print(f"-> {out}")


if __name__ == "__main__":
    main()
