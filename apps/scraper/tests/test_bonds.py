"""Test du parseur d'obligations (sur un BOC réel en fixture)."""

from __future__ import annotations

from collections import Counter
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from brvm_scraper.bonds import _lignes, parse_bonds

FIXTURE = Path(__file__).parent / "fixtures" / "boc_20260716.pdf"
SEANCE = date(2026, 7, 16)


def test_parse_bonds() -> None:
    bonds = {b.code: b for b in parse_bonds(FIXTURE.read_bytes(), SEANCE)}
    assert Counter(b.type for b in bonds.values()) == {
        "souveraine": 159,
        "institution": 10,
        "entreprise": 10,
        "fctc": 25,
        "sukuk": 2,
        "convertible": 1,
    }
    assert all(b.valeur_nominale and b.periode and b.prochain_coupon for b in bonds.values())

    # Le titre continue sur la ligne suivante, comme la valeur échangée de TPCI.O69.
    fidelis = bonds["FDFINBF.O3"]
    assert fidelis.titre == "FIDELIS FINANCE PME ELAN CROISSANCE UMOA 2 - 7% 2025- 2030"
    assert (fidelis.taux_coupon_pct, fidelis.maturite) == (7.0, 2030)
    assert fidelis.emetteur == "Fidelis Finance"
    assert bonds["TPCI.O69"].valeur_transigee == 1_000_000_000

    sonatel = bonds["SNTS.O2"]
    assert sonatel.titre == "SONATEL 6,50% 2020-2027" and sonatel.ex_coupon
    assert (sonatel.valeur_nominale, sonatel.coupon_couru, sonatel.coupon_net) == (3000, 90.9, 90.9)
    assert sonatel.prochain_coupon == date(2026, 7, 16)
    assert (sonatel.cours_reference, sonatel.cours_jour, sonatel.mention) == (
        3000,
        None,
        "non_cote",
    )

    boad = bonds["FBOAD.O1"]
    assert (boad.cours_jour, boad.volume, boad.valeur_transigee) == (4600, 1000, 4_600_000)
    assert boad.prochain_coupon == date(2026, 9, 21) and boad.amortissement == "AC"


def test_repere_decale_et_chiffres_sans_table() -> None:
    def mot(x: float, haut: float, texte: str) -> dict:
        return {"x0": x, "x1": x + 4, "top": haut, "text": texte}

    mots = [
        mot(20, 100.0, "TPCI.O1"),
        mot(60, 100.0, "TPCI"),
        mot(60, 107.0, "2020-2030"),
        mot(20, 118.4, "TPCI.O2"),
        mot(60, 118.4, "SONATEL"),
        mot(152, 118.1, "(*)"),  # imprimé au-dessus de sa ligne
        mot(360, 118.4, "1(cid:0)(cid:24)(cid:19)"),
    ]
    page = SimpleNamespace(extract_words=lambda: mots)
    premiere, seconde = _lignes(page)  # ty: ignore[invalid-argument-type]
    assert premiere[1] == "TPCI 2020-2030"
    assert (seconde[1], seconde[7]) == ("SONATEL (*)", "1 50")
