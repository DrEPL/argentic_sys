"""Test du parseur de fiche société (sur une fiche réelle en fixture)."""

from __future__ import annotations

from pathlib import Path

from brvm_scraper.fiches import parse_fiche

FIXTURE = Path(__file__).parent / "fixtures" / "fiche_agl.html"


def test_parse_fiche_agl() -> None:
    info = parse_fiche(FIXTURE.read_text(encoding="utf-8"))
    assert info["ticker"] == "SDSC"
    assert info["flottant_pct"] == 25.01
    assert info["nombre_actions"] == 54435300
    assert info["capital_social"] == 10887060000
    assert info["secteur"] == "TRANSPORT"
