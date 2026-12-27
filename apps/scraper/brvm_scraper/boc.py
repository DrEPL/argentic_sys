"""Téléchargement et parsing du Bulletin Officiel de la Cote (BOC) de la BRVM.

Le BOC utilise l'espace à la fois comme séparateur de milliers (« 15 930 ») et de
colonnes ; le parsing textuel est donc ambigu et produit des valeurs fausses
silencieusement. On segmente les colonnes sur les **coordonnées x** des mots.
Respecte le Crawl-delay de robots.txt. (Voir DECISIONS.md.)
"""

from __future__ import annotations

import io
import re
import time
from datetime import date as Date
from pathlib import Path

import pdfplumber
import requests
from pydantic import ValidationError

from .config import (
    BOC_SUFFIXES,
    BOC_URL_TEMPLATE,
    COLUMN_GAP_PT,
    CRAWL_DELAY_SECONDS,
    DEFAULT_CACHE_DIR,
    HTTP_HEADERS,
    HTTP_TIMEOUT_SECONDS,
    RETRY_DELAY_SECONDS,
)
from .models import StockQuote

_TICKER_RE = re.compile(r"^[A-Z]{2,6}$")
_MOIS = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)
_DATE_BULLETIN_RE = re.compile(
    rf"(\d{{1,2}})(?:er)?\s+({'|'.join(_MOIS)})\s+(\d{{4}})", re.IGNORECASE
)
# Indices de marché affichés en tête du bulletin -> code de la collection indices_daily.
_INDICES_ENTETE = {
    "BRVMC": re.compile(r"BRVM COMPOSITE\s+(\d[\d ]*,\d+)"),
    "BRVM30": re.compile(r"BRVM 30\s+(\d[\d ]*,\d+)"),
}
# Mentions écrites à la place des cours (légende du bulletin) -> motif du journal de collecte.
_MENTIONS = {"SP": "suspendu", "NC": "non_cote"}
_FIELD_NAMES = (
    "cours_precedent",
    "ouverture",
    "cloture",
    "variation_jour_pct",
    "volume",
    "valeur_transigee",
    "cours_reference",
    "variation_annee_pct",
)


class BOCUnavailableError(RuntimeError):
    """Le site répond, mais n'a aucun BOC pour la date demandée."""


class SiteBRVMError(RuntimeError):
    """Le site ne répond pas normalement : on ne peut pas savoir si le BOC existe."""


def _to_float(raw: str) -> float | None:
    """Convertit un nombre au format BOC (« 15 930 » / « 0,44 % ») en float."""
    cleaned = raw.replace("%", "").replace(" ", "").replace("\xa0", "").replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _telecharger(session: requests.Session, url: str) -> bytes | None:
    """Télécharge un PDF. Retourne None s'il n'existe pas (404) ; deux essais en cas de panne.

    Raises
    ------
    SiteBRVMError
        Si le site ne répond pas, renvoie une erreur ou autre chose qu'un PDF (maintenance…).
    """
    motif = ""
    for pause in (RETRY_DELAY_SECONDS, 0):
        try:
            resp = session.get(url, headers=HTTP_HEADERS, timeout=HTTP_TIMEOUT_SECONDS)
        except requests.Timeout:
            motif = "délai de réponse dépassé"
        except requests.RequestException as exc:
            motif = f"connexion impossible ({type(exc).__name__})"
        else:
            if resp.status_code == 200 and resp.content[:4] == b"%PDF":
                return resp.content
            if resp.status_code in (404, 410):
                return None
            motif = f"code HTTP {resp.status_code}"
            if resp.status_code == 200:
                motif = "page reçue à la place du PDF"
        finally:
            time.sleep(CRAWL_DELAY_SECONDS)
        time.sleep(pause)
    raise SiteBRVMError(motif)


def fetch_boc(
    day: Date,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    session: requests.Session | None = None,
) -> bytes:
    """Récupère le PDF du BOC d'une séance. Cache disque ; respecte le crawl-delay.

    Raises
    ------
    BOCUnavailableError
        Si le site n'a pas de bulletin à cette date.
    SiteBRVMError
        Si le site est en panne.
    """
    stamp = f"{day:%Y%m%d}"
    cached = cache_dir / f"{stamp}.pdf"
    if cached.exists():
        return cached.read_bytes()

    sess = session or requests.Session()
    for suffix in BOC_SUFFIXES:
        pdf = _telecharger(sess, BOC_URL_TEMPLATE.format(date=stamp, suffix=suffix))
        if pdf is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)
            cached.write_bytes(pdf)
            return pdf
    raise BOCUnavailableError(f"Aucun BOC pour {day.isoformat()}")


def oublier_boc(day: Date, cache_dir: Path = DEFAULT_CACHE_DIR) -> None:
    """Retire un bulletin du cache disque, pour le retélécharger au prochain essai."""
    (cache_dir / f"{day:%Y%m%d}.pdf").unlink(missing_ok=True)


def _group_cells(words: list[dict]) -> list[str]:
    """Regroupe les mots d'une ligne en cellules selon l'écart horizontal."""
    cells: list[str] = []
    current: list[str] = []
    prev_x1: float | None = None
    for word in words:
        if prev_x1 is not None and (word["x0"] - prev_x1) > COLUMN_GAP_PT:
            cells.append(" ".join(current))
            current = []
        current.append(word["text"])
        prev_x1 = word["x1"]
    if current:
        cells.append(" ".join(current))
    return cells


def _parse_row(cells: list[str], day: Date) -> StockQuote | None:
    """Transforme une ligne de cellules en cotation, ou None si ce n'en est pas une."""
    if len(cells) < 10 or not _TICKER_RE.match(cells[0]):
        return None
    values = [c for c in cells[2:] if c.strip() != "%"]
    nums = [_to_float(v) for v in values[:8]]
    if len(nums) < 8 or any(n is None for n in nums):
        return None
    f = [n for n in nums if n is not None]
    try:
        return StockQuote(
            date=day,
            ticker=cells[0],
            nom=cells[1],
            cours_precedent=f[0],
            ouverture=f[1],
            cloture=f[2],
            variation_jour_pct=f[3],
            volume=f[4],
            valeur_transigee=f[5],
            cours_reference=f[6],
            variation_annee_pct=f[7],
        )
    except ValidationError:
        return None


def _parse_mention(cells: list[str]) -> tuple[str, str] | None:
    """Ticker et motif d'une action sans cours du jour (suspendue ou non cotée), sinon None."""
    if not _TICKER_RE.match(cells[0]):
        return None
    motifs = [_MENTIONS[c] for c in cells[2:] if c in _MENTIONS]
    return (cells[0], motifs[0]) if motifs else None


def lire_actions(pdf_bytes: bytes, day: Date) -> tuple[list[StockQuote], dict[str, str]]:
    """Extrait d'un BOC les cotations actions et les titres sans cours (ticker -> motif).

    Les cotations actions sont contiguës en début de BOC (pages ~2-3). Dès qu'une page
    n'apporte plus de cotation après en avoir trouvé, on s'arrête : inutile de parser les
    ~15 pages suivantes (obligations, annexes). Gain de vitesse ~4x.
    """
    quotes: list[StockQuote] = []
    sans_cours: dict[str, str] = {}
    seen: set[str] = set()
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            lines: dict[int, list[dict]] = {}
            for word in page.extract_words():
                lines.setdefault(round(word["top"] / 3), []).append(word)
            new_on_page = 0
            for key in sorted(lines):
                cells = _group_cells(sorted(lines[key], key=lambda w: w["x0"]))
                if mention := _parse_mention(cells):
                    sans_cours[mention[0]] = mention[1]
                quote = _parse_row(cells, day)
                if quote is not None and quote.ticker not in seen:
                    seen.add(quote.ticker)
                    quotes.append(quote)
                    new_on_page += 1
            if quotes and new_on_page == 0:
                break
    return quotes, sans_cours


def parse_actions(pdf_bytes: bytes, day: Date) -> list[StockQuote]:
    """Cotations actions d'un BOC, une par titre."""
    return lire_actions(pdf_bytes, day)[0]


def ingest_actions(day: Date, cache_dir: Path = DEFAULT_CACHE_DIR) -> list[StockQuote]:
    """Télécharge puis parse les cotations actions d'une séance."""
    return parse_actions(fetch_boc(day, cache_dir=cache_dir), day)


def parse_entete(pdf_bytes: bytes) -> tuple[Date | None, dict[str, float]]:
    """Lit la première page du BOC : date imprimée et niveau des indices de marché.

    Returns
    -------
    tuple[date | None, dict[str, float]]
        Date de la séance (None si illisible) et valeurs par code d'indice (BRVMC, BRVM30).
    """
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        texte = pdf.pages[0].extract_text() or ""
    jour = None
    if trouve := _DATE_BULLETIN_RE.search(texte):
        mois = _MOIS.index(trouve.group(2).lower()) + 1
        jour = Date(int(trouve.group(3)), mois, int(trouve.group(1)))
    indices: dict[str, float] = {}
    for code, motif in _INDICES_ENTETE.items():
        valeur = _to_float(m.group(1)) if (m := motif.search(texte)) else None
        if valeur:
            indices[code] = valeur
    return jour, indices
