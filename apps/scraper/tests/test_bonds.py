"""Test du parseur d'obligations (sur un BOC réel en fixture)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from brvm_scraper.bonds import parse_bonds

FIXTURE = Path(__file__).parent / "fixtures" / "boc_20260716.pdf"
SEANCE = date(2026, 7, 16)


def test_parse_bonds() -> None:
    bonds = parse_bonds(FIXTURE.read_bytes(), SEANCE)
    assert len(bonds) > 100  # ~133 obligations dans ce BOC
    assert len({b.code for b in bonds}) == len(bonds)  # codes uniques

    eom = next(b for b in bonds if b.code == "EOM.O10")
    assert eom.type == "souveraine"
    assert eom.taux_coupon_pct == 6.20
    assert eom.maturite == 2029
    assert eom.valeur_nominale == 10000
    assert eom.periode == "A"
