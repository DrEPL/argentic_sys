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
from collections.abc import Iterable
from datetime import date as Date
from datetime import datetime
from itertools import chain
from pathlib import Path
from typing import NamedTuple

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
_CID_RE = re.compile(r"\(cid:(\d+)\)")
MOIS = (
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
    rf"(\d{{1,2}})(?:er)?\s+({'|'.join(MOIS)})\s+(\d{{4}})", re.IGNORECASE
)
# Indices de la première page -> code de la collection indices_daily. Dans les tableaux par
# compartiment et par secteur, le nombre de sociétés précède la valeur.
_TABLEAU = {
    "BRVMPR": "BRVM-PRESTIGE",
    "BRVMPA": "BRVM-PRINCIPAL",
    "BRVM-TEL": "BRVM - TELECOMMUNICATIONS",
    "BRVM-CD": "BRVM - CONSOMMATION DISCRETIONNAIRE",
    "BRVM-SF": "BRVM - SERVICES FINANCIERS",
    "BRVM-CB": "BRVM - CONSOMMATION DE BASE",
    "BRVM-IN": "BRVM - INDUSTRIELS",
    "BRVM-EN": "BRVM - ENERGIE",
    "BRVM-SP": "BRVM - SERVICES PUBLICS",
}
# Code imprimé sous le symbole de chaque action -> secteur (légende du bulletin).
SECTEURS = {
    "TEL": "TELECOMMUNICATIONS",
    "FIN": "SERVICES FINANCIERS",
    "CD": "CONSOMMATION DISCRETIONNAIRE",
    "CB": "CONSOMMATION DE BASE",
    "IND": "INDUSTRIELS",
    "ENE": "ENERGIE",
    "SPU": "SERVICES PUBLICS",
}
_SECTEUR_RE = re.compile(rf"^([A-Z]{{2,6}}) .*\n({'|'.join(SECTEURS)})\b", re.MULTILINE)
INDICES = {
    "BRVM30": re.compile(r"BRVM 30\s+(\d[\d ]*,\d+)"),
    **{
        code: re.compile(rf"^{nom}(?: \(\*+\))? \d+ (\d[\d ]*,\d+) ", re.MULTILINE)
        for code, nom in _TABLEAU.items()
    },
    # En dernier : la collecte s'en sert pour marquer une séance complète.
    "BRVMC": re.compile(r"BRVM COMPOSITE\s+(\d[\d ]*,\d+)"),
}
# Mentions écrites à la place des cours (légende du bulletin) -> motif du journal de collecte.
MENTIONS = {"SP": "suspendu", "NC": "non_cote"}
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
# Colonne « Dernier dividende payé » : net et date (« 721,6 18-août-25 », « ,92 30-juin-26 »).
_DERNIER_DIVIDENDE_RE = re.compile(r"(\d[\d ]*(?:,\d+)?|,\d+) (\d{1,2})-([a-zéû]+)\.?-(\d{2})\b")
# PER, en fin de ligne : le rendement qui le précède se termine, lui, par « % ».
_PER_RE = re.compile(r"(?:^|[% ])(\d[\d ]*,\d{2})$")
# Écart admis entre le prix moyen d'une séance et le cours précédent (variation limitée à 7,5 %).
ECART_PRIX_MOYEN = 0.10
_CAPITALISATION_RE = re.compile(
    r"Capitalisation boursière \(FCFA\)\(Actions & Droits\) (\d[\d ]*\d) "
    r"(?:-?\d+,\d+ %|Capitalisation)"  # la variation manque certains jours
)


class SansCours(NamedTuple):
    """Titre coté, mais sans cours le jour du bulletin."""

    motif: str  # suspendu ou non_cote
    cours: float | None  # dernier cours connu, que la BRVM garde dans sa capitalisation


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


def rendre_lisible(texte: str) -> str:
    """Traduit les caractères d'un BOC que pdfplumber rend sous la forme « (cid:11) ».

    Certaines polices n'ont pas de table de caractères : seul reste le rang du glyphe, 29 de moins
    que le code ASCII, et 0 pour une espace.
    """
    return _CID_RE.sub(lambda m: chr(max(int(m[1]) + 29, 32)), texte)


def telecharger_pdf(session: requests.Session, url: str) -> bytes | None:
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
        pdf = telecharger_pdf(sess, BOC_URL_TEMPLATE.format(date=stamp, suffix=suffix))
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


def _dernier_dividende(cells: list[str], day: Date) -> tuple[float, datetime] | None:
    """Montant net et date du dernier dividende payé, lus après les cours d'une ligne d'action."""
    if (trouve := _DERNIER_DIVIDENDE_RE.search(" ".join(cells))) is None:
        return None
    montant = _to_float(trouve[1])
    mois = next((i for i, m in enumerate(MOIS, 1) if m.startswith(trouve[3])), None)
    if montant is None or mois is None:
        return None
    annee = day.year // 100 * 100 + int(trouve[4])
    return montant, datetime(annee if annee <= day.year else annee - 100, mois, int(trouve[2]))


def _parse_row(cells: list[str], day: Date) -> StockQuote | None:
    """Transforme une ligne de cellules en cotation, ou None si ce n'en est pas une."""
    if len(cells) < 9 or not _TICKER_RE.match(cells[0]):
        return None
    # La veille d'une opération sur titre, une mention « (Val-T) » s'intercale entre les nombres.
    nombres = [c for c in cells[2:] if not c.startswith("(")]
    values = "|".join(nombres).replace("|%", " %").split("|")
    f = [n for n in (_to_float(v) for v in values[:7]) if n is not None]
    if len(f) < 7:
        return None
    # Un titre coté depuis moins d'un an n'a pas de variation annuelle : la suite est décalée.
    annee = _to_float(values[7]) if len(values) > 7 and values[7].endswith("%") else None
    suite = values[7:] if annee is None else values[8:]
    dividende = _dernier_dividende(suite, day)
    per = _PER_RE.search(" ".join(suite))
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
            variation_annee_pct=annee,
            dernier_dividende_net=dividende[0] if dividende else None,
            dernier_dividende_date=dividende[1] if dividende else None,
            per=_to_float(per[1]) if per else None,
        )
    except ValidationError:
        return None


def _completer_valeur(quote: StockQuote, dessous: Iterable[dict]) -> StockQuote:
    """Rend à la valeur transigée ses trois derniers chiffres, imprimés à la ligne du dessous.

    Cela arrive à partir d'un milliard de FCFA. Un nombre du dessous n'est retenu que si la valeur
    complète correspond au volume échangé.
    """
    for mot in dessous:
        if re.fullmatch(r"\d{3}", mot["text"]):
            valeur = quote.valeur_transigee * 1000 + int(mot["text"])
            attendue = quote.volume * quote.cours_precedent
            if abs(valeur - attendue) <= ECART_PRIX_MOYEN * attendue:
                return quote.model_copy(update={"valeur_transigee": valeur})
    return quote


def _parse_mention(cells: list[str]) -> tuple[str, SansCours] | None:
    """Ticker d'une action sans cours du jour (suspendue ou non cotée), avec son motif."""
    if not _TICKER_RE.match(cells[0]):
        return None
    motifs = [MENTIONS[c] for c in cells[2:] if c in MENTIONS]
    return (cells[0], SansCours(motifs[0], _to_float(cells[2]))) if motifs else None


def lire_actions(pdf_bytes: bytes, day: Date) -> tuple[list[StockQuote], dict[str, SansCours]]:
    """Extrait d'un BOC les cotations actions et les titres sans cours, par ticker.

    Les cotations actions sont contiguës en début de BOC (pages ~2-3). Dès qu'une page
    n'apporte plus de cotation après en avoir trouvé, on s'arrête : inutile de parser les
    ~15 pages suivantes (obligations, annexes). Gain de vitesse ~4x.
    """
    quotes: list[StockQuote] = []
    sans_cours: dict[str, SansCours] = {}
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
                    dessous = chain.from_iterable(lines.get(key + i, []) for i in (1, 2, 3))
                    quotes.append(_completer_valeur(quote, dessous))
                    new_on_page += 1
            if quotes and new_on_page == 0:
                break
    return quotes, sans_cours


def parse_actions(pdf_bytes: bytes, day: Date) -> list[StockQuote]:
    """Cotations actions d'un BOC, une par titre."""
    return lire_actions(pdf_bytes, day)[0]


def lire_secteurs(pdf_bytes: bytes) -> dict[str, str]:
    """Secteur officiel de chaque action, suspendue ou non, par ticker.

    Autour d'un détachement de dividende, la mise en page fait parfois manquer un titre.
    """
    secteurs: dict[str, str] = {}
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            lus = _SECTEUR_RE.findall(page.extract_text() or "")
            if secteurs and not lus:
                break
            secteurs |= {ticker: SECTEURS[code] for ticker, code in lus}
    return secteurs


def lire_operations(pdf_bytes: bytes) -> list[tuple[str, str]]:
    """Lignes du tableau « Opérations en cours » : (émetteur, texte de l'opération).

    Le tableau, dont les cellules sont tracées, peut se poursuivre en haut de la page suivante. Il
    s'arrête au tableau des avis.
    """
    operations: list[tuple[str, str]] = []
    commence = False
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            if not commence and "OPERATIONS EN COURS" not in (page.extract_text() or ""):
                continue
            for tableau in page.extract_tables():
                if tableau[0][0] == "Entité":
                    return operations
                commence = commence or tableau[0] == ["Emetteur", "Opération"]
                if not commence:
                    continue
                for ligne in tableau:
                    if len(ligne) == 2 and ligne[0] and ligne[1] and ligne[0] != "Emetteur":
                        operations.append((" ".join(ligne[0].split()), " ".join(ligne[1].split())))
    return operations


def ingest_actions(day: Date, cache_dir: Path = DEFAULT_CACHE_DIR) -> list[StockQuote]:
    """Télécharge puis parse les cotations actions d'une séance."""
    return parse_actions(fetch_boc(day, cache_dir=cache_dir), day)


def lire_capitalisation(pdf_bytes: bytes) -> float | None:
    """Capitalisation totale des actions, imprimée sur la première page du BOC."""
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        trouve = _CAPITALISATION_RE.search(pdf.pages[0].extract_text() or "")
    return _to_float(trouve[1]) if trouve else None


def parse_entete(pdf_bytes: bytes) -> tuple[Date | None, dict[str, float]]:
    """Lit la première page du BOC : date imprimée et niveau des onze indices.

    Returns
    -------
    tuple[date | None, dict[str, float]]
        Date de la séance (None si illisible) et valeurs par code d'indice.
    """
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        texte = rendre_lisible(pdf.pages[0].extract_text() or "")
    jour = None
    if trouve := _DATE_BULLETIN_RE.search(texte):
        mois = MOIS.index(trouve.group(2).lower()) + 1
        jour = Date(int(trouve.group(3)), mois, int(trouve.group(1)))
    indices: dict[str, float] = {}
    for code, motif in INDICES.items():
        valeur = _to_float(m.group(1)) if (m := motif.search(texte)) else None
        if valeur:
            indices[code] = valeur
    return jour, indices
