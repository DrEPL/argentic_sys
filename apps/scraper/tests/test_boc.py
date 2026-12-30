"""Tests du parseur BOC sur un bulletin réel (fixture)."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime
from pathlib import Path

import pytest
import requests

from brvm_scraper import (
    BOCUnavailableError,
    SiteBRVMError,
    boc,
    check_coherence,
    fetch_boc,
    parse_actions,
)
from brvm_scraper.boc import _parse_mention, _parse_row, _to_float

FIXTURE = Path(__file__).parent / "fixtures" / "boc_20260716.pdf"
SEANCE = date(2026, 7, 16)


@pytest.fixture(scope="module")
def quotes() -> list:
    return parse_actions(FIXTURE.read_bytes(), SEANCE)


def test_extrait_les_47_actions(quotes: list) -> None:
    assert len(quotes) == 47
    assert len({q.ticker for q in quotes}) == 47  # tickers uniques


def test_toutes_les_cotations_sont_coherentes(quotes: list) -> None:
    # Le BOC est cohérent à 47/47 : variation publiée == variation recalculée.
    assert check_coherence(quotes) == []


def test_secteur_de_chaque_action(quotes: list) -> None:
    secteurs = boc.lire_secteurs(FIXTURE.read_bytes())
    assert set(secteurs) == {q.ticker for q in quotes}
    # Nombres de sociétés imprimés dans le tableau des indices sectoriels.
    assert Counter(secteurs.values()) == {
        "TELECOMMUNICATIONS": 3,
        "CONSOMMATION DISCRETIONNAIRE": 7,
        "SERVICES FINANCIERS": 16,
        "CONSOMMATION DE BASE": 9,
        "INDUSTRIELS": 6,
        "ENERGIE": 4,
        "SERVICES PUBLICS": 2,
    }


def test_valeurs_connues_nestle(quotes: list) -> None:
    ntlc = next(q for q in quotes if q.ticker == "NTLC")
    assert ntlc.cours_precedent == 15930
    assert ntlc.cloture == 16000
    assert ntlc.variation_jour_pct == pytest.approx(0.44, abs=0.01)


def test_pas_de_valeurs_aberrantes(quotes: list) -> None:
    for q in quotes:
        assert q.cloture > 0
        assert q.volume >= 0
        assert q.date == SEANCE


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("15 930", 15930.0), ("0,44 %", 0.44), ("-3,53", -3.53), ("abc", None)],
)
def test_to_float(raw: str, expected: float | None) -> None:
    assert _to_float(raw) == expected


# Lignes réelles des bulletins du 22/12/2026 (SICC, SEMC) et du 17/12/2026 (UNLC).
@pytest.mark.parametrize(
    ("ligne", "attendu"),
    [
        ("SICC|SICOR CI|8 400|SP|SP|0,00 %|8 400|154,55 %|1919 25-sept.-00", ("suspendu", 8400)),
        (
            "SEMC|SONOCO METAL|1 495|SP|SP|0,00 %|1 495|113,57 %|14|28-déc.-21|0,94 % 837,31",
            ("suspendu", 1495),
        ),
        (
            "UNLC|UNILEVER CI|45 000|NC|NC|0,00 %|45 000|31,48 %|1233|9-juil.-12|645,37",
            ("non_cote", 45000),
        ),
    ],
)
def test_action_sans_cours_reconnue(ligne: str, attendu: tuple[str, float]) -> None:
    cells = ligne.split("|")
    assert _parse_mention(cells) == (cells[0], attendu)
    assert _parse_row(cells, SEANCE) is None


def test_mention_de_valeur_theorique() -> None:
    # SONATEL, bulletin du 23/10/2026, veille du fractionnement.
    ligne = "SNTS|SONATEL SN|42 000|42 500|43 850|4,40 %|35 656|1 550 361|(Val-T)|4 385|67,88 %"
    cells: list[str] = list(ligne.split("|"))
    quote = _parse_row(cells, SEANCE)
    assert quote is not None
    assert (quote.cloture, quote.cours_reference, quote.variation_annee_pct) == (43850, 4385, 67.88)


# ECOBANK, bulletin du 07/07/2026 : la valeur s'imprime « 1 590 670 », puis « 700 » dessous.
@pytest.mark.parametrize(
    ("volume", "valeur"),
    [(102_038, 1_590_670_700), (102, 1_590_670)],  # 102 titres : le « 700 » ne serait pas la suite
)
def test_valeur_d_un_milliard_sur_deux_lignes(
    monkeypatch: pytest.MonkeyPatch, volume: int, valeur: int
) -> None:
    cellules = [
        (37.6, "ECOC"),
        (67.6, "ECOBANK"),
        (171.0, "16 500"),
        (198.7, "17 200"),
        (226.7, "16 640"),
        (262.7, "0,85 %"),
        (294.5, str(volume)),
        (329.0, "1 590 670"),
        (376.3, "16 640"),
        (427.8, "4,00 %"),
    ]
    mots = [{"text": t, "x0": x, "x1": x + 15, "top": 239.0} for x, t in cellules]
    mots += [
        {"text": "FIN", "x0": 20.6, "x1": 29.2, "top": 246.0},
        {"text": "700", "x0": 347.0, "x1": 356.4, "top": 246.0},
    ]

    class Page:
        def extract_words(self) -> list[dict]:
            return mots

    class Pdf:
        pages = [Page()]

        def __enter__(self) -> Pdf:
            return self

        def __exit__(self, *exc: object) -> None:
            pass

    monkeypatch.setattr(boc.pdfplumber, "open", lambda flux: Pdf())
    (quote,) = parse_actions(b"", SEANCE)
    assert (quote.volume, quote.valeur_transigee) == (volume, valeur)


# En perte, la ligne s'arrête au cours de référence.
@pytest.mark.parametrize(("fin", "per"), [("|14,67", 14.67), ("", None)])
def test_titre_cote_depuis_moins_d_un_an(fin: str, per: float | None) -> None:
    # Bridge Bank, bulletin du 24/12/2026 : ni variation annuelle, ni dividende.
    ligne = f"BBGC|BRIDGE BANK GROUP CI|7 995|7 980|7 980|-0,19|%|4 316|34 441 680|7 980{fin}"
    quote = _parse_row(ligne.split("|"), SEANCE)
    assert quote is not None
    assert (quote.variation_annee_pct, quote.per, quote.cours_reference) == (None, per, 7980)


@pytest.mark.parametrize("suite", ["-0,35 %", "0,35 %", "Capitalisation boursière (FCFA)"])
def test_capitalisation_avec_ou_sans_variation(suite: str) -> None:
    ligne = f"Capitalisation boursière (FCFA)(Actions & Droits) 18 123 934 503 220 {suite}"
    trouve = boc._CAPITALISATION_RE.search(ligne)
    assert trouve is not None and trouve[1] == "18 123 934 503 220"


def test_dernier_dividende_paye(quotes: list) -> None:
    lus = {q.ticker: (q.dernier_dividende_net, q.dernier_dividende_date) for q in quotes}
    assert all(net and jour for net, jour in lus.values())
    assert lus["NTLC"] == (721.6, datetime(2025, 8, 18))
    assert lus["ETIT"] == (0.92, datetime(2026, 6, 30))  # imprimé « ,92 »
    assert lus["SICC"] == (1919, datetime(2000, 9, 25))
    # Titre jamais payeur : la colonne est vide.
    assert boc._dernier_dividende(["4,51 %", "19,16"], SEANCE) is None


def test_per_et_capitalisation(quotes: list) -> None:
    pers = {q.ticker: q.per for q in quotes}
    assert (pers["NTLC"], pers["SAFC"], pers["BNBC"]) == (19.16, 50.97, 556.5)
    # Sociétés en perte : pas de PER, le rendement ou la date termine la ligne.
    assert {t for t, per in pers.items() if per is None} == {"SCRC", "SICC", "UNXC", "STAC"}
    assert boc.lire_capitalisation(FIXTURE.read_bytes()) == 18_488_207_038_541


def test_operations_en_cours() -> None:
    operations = boc.lire_operations(FIXTURE.read_bytes())
    assert [emetteur for emetteur, _ in operations] == [
        "SOLIBRA",
        "CIE CI",
        "BIIC",
        "TOTALENERGIES MARKETING SN",
        "SIB",
    ]
    assert operations[0][1] == (
        "Paiement de dividendes de 2 127 F CFA par action (IRVM applicable de 12 % pour les "
        "personnes physiques et 10 % pour les personnes morales), le 30/07/2026"
    )


def test_operations_a_cheval_sur_deux_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    # Comme le 01/07/2026 : la suite du tableau est en haut de la page suivante, sans en-tête.
    class Page:
        def __init__(self, texte: str, *tableaux: list) -> None:
            self.extract_text = lambda: texte
            self.extract_tables = lambda: list(tableaux)

    class Pdf:
        pages = [
            Page("OBLIGATIONS", [["EOM.O10", "ETAT DU MALI"]]),
            Page(
                "OPERATIONS EN COURS", [["A", "B"]], [["Emetteur", "Opération"], ["SIB", "un\n1"]]
            ),
            Page("", [["BIIC", "deux"]], [["Entité", "N°", "Nature", "Objet"]], [["X", "Y"]]),
        ]

        def __enter__(self) -> Pdf:
            return self

        def __exit__(self, *exc: object) -> None:
            pass

    monkeypatch.setattr(boc.pdfplumber, "open", lambda flux: Pdf())
    assert boc.lire_operations(b"") == [("SIB", "un 1"), ("BIIC", "deux")]


def test_mention_ignoree_hors_actions(quotes: list) -> None:
    assert boc.lire_actions(FIXTURE.read_bytes(), SEANCE) == (quotes, {})
    assert _parse_mention(["EOM.O10", "ETAT DU MALI", "10 000", "10 000", "NC"]) is None


class FauxSite:
    """Session HTTP qui rejoue des réponses : code et contenu, ou exception."""

    def __init__(self, *reponses: tuple[int, bytes] | Exception) -> None:
        self.reponses = list(reponses)

    def get(self, url: str, **options: object) -> requests.Response:
        reponse = self.reponses.pop(0) if len(self.reponses) > 1 else self.reponses[0]
        if isinstance(reponse, Exception):
            raise reponse
        resp = requests.Response()
        resp.status_code, resp._content = reponse
        return resp


@pytest.fixture
def sans_attente(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(boc.time, "sleep", lambda secondes: None)


@pytest.mark.usefixtures("sans_attente")
def test_bulletin_absent_n_est_pas_une_panne(tmp_path: Path) -> None:
    with pytest.raises(BOCUnavailableError):
        fetch_boc(SEANCE, tmp_path, FauxSite((404, b"")))  # ty: ignore[invalid-argument-type]


@pytest.mark.usefixtures("sans_attente")
@pytest.mark.parametrize(
    ("reponse", "motif"),
    [
        ((503, b""), "code HTTP 503"),
        ((403, b""), "code HTTP 403"),
        ((200, b"<html>maintenance"), "page reçue à la place du PDF"),
        (requests.ReadTimeout(), "délai de réponse dépassé"),
        (requests.ConnectionError(), "connexion impossible"),
    ],
)
def test_panne_du_site(tmp_path: Path, reponse: tuple[int, bytes] | Exception, motif: str) -> None:
    with pytest.raises(SiteBRVMError, match=motif):
        fetch_boc(SEANCE, tmp_path, FauxSite(reponse))  # ty: ignore[invalid-argument-type]


@pytest.mark.usefixtures("sans_attente")
def test_erreur_passagere_reessayee(tmp_path: Path) -> None:
    site = FauxSite((502, b""), (404, b""), (200, b"%PDF-1.7"))
    assert fetch_boc(SEANCE, tmp_path, site) == b"%PDF-1.7"  # ty: ignore[invalid-argument-type]
    assert fetch_boc(SEANCE, tmp_path, FauxSite((503, b""))) == b"%PDF-1.7"  # ty: ignore[invalid-argument-type]
