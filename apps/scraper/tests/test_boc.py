"""Tests du parseur BOC sur un bulletin réel (fixture)."""

from __future__ import annotations

from datetime import date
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
        ("SICC|SICOR CI|8 400|SP|SP|0,00 %|8 400|154,55 %|1919 25-sept.-00", "suspendu"),
        (
            "SEMC|SONOCO METAL|1 495|SP|SP|0,00 %|1 495|113,57 %|14|28-déc.-21|0,94 % 837,31",
            "suspendu",
        ),
        (
            "UNLC|UNILEVER CI|45 000|NC|NC|0,00 %|45 000|31,48 %|1233|9-juil.-12|645,37",
            "non_cote",
        ),
    ],
)
def test_action_sans_cours_reconnue(ligne: str, attendu: str) -> None:
    cells = ligne.split("|")
    assert _parse_mention(cells) == (cells[0], attendu)
    assert _parse_row(cells, SEANCE) is None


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
