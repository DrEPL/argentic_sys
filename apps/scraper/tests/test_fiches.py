"""Test du parseur de fiche société (sur une fiche réelle en fixture)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from brvm_scraper.fiches import parse_fiche

FIXTURE = Path(__file__).parent / "fixtures" / "fiche_agl.html"


def test_parse_fiche_agl() -> None:
    info = parse_fiche(FIXTURE.read_text(encoding="utf-8"))
    assert info["ticker"] == "SDSC"
    assert (info["flottant_fiche_pct"], info["fiche_date"]) == (25.01, datetime(2022, 12, 31))
    assert info["capital_social"] == 10887060000
    assert info["secteur"] == "TRANSPORT"


@pytest.mark.parametrize(
    ("ligne", "flottant"),
    [
        ("BOA WEST AFRICA 64,18% BLOC FLOTTANT 35,82%", 35.82),
        # Coris : un « <br /> » dans un attribut coupe la balise.
        ('BLOC FLOTTANT</td><td style="width: 9pt;<br />border: 0">30,46%', 30.46),
        ("BLOC FLOTTANT (DIVERS PORTEURS) 43,35", 43.35),
        ("BLOC FLOTTANT - BRVM 30,9", 30.9),
        # CIE : le chiffre qui suit est la part de l'État, pas le flottant.
        ("BLOC FLOTTANT ETAT DE COTE D'IVOIRE 15,00 % DIVERS PORTEURS 30,95 %", None),
    ],
)
def test_flottant_selon_la_mise_en_page(ligne: str, flottant: float | None) -> None:
    html = f"""<!--[if gte mso 9]><xml>FLOTTANT 1</xml><![endif]--><style>p {{ margin: 2 }}</style>
    <p>Capital social : 27.450.000.000</p><p>Nombre total d'actions (au 31/12/2025)
    27.450.000</p><td>{ligne}</td>"""
    info = parse_fiche(html)
    assert info["flottant_fiche_pct"] == flottant
    assert (info["fiche_date"], info["capital_social"]) == (datetime(2025, 12, 31), 27_450_000_000)
