"""Tests unitaires du parseur OHLCV (backfill), sans réseau ni base."""

from __future__ import annotations

from datetime import date

from brvm_scraper.backfill import ajuster_fractionnements, parse_ohlcv

HEADER = "\ufeffDate;Clôture;Plus bas;Plus haut;Ouverture;Volume Titres;Volume FCFA;Variation %\n"


def _csv(*lignes: str) -> bytes:
    return (HEADER + "\n".join(lignes) + "\n").encode()


def test_parse_ohlcv_corrige_inversion_bas_ouverture() -> None:
    # BRIDGE BANK, 23/12/2026 : le « plus bas » publié (7 990) dépasse la clôture (7 950).
    ligne = "23/12/2026;7 950;7 990;8 050;7 950;7 016;56 128 000;-0.50%"
    (bar,) = parse_ohlcv(_csv(ligne), "bbgc")
    assert bar.ticker == "BBGC"  # normalisé en majuscules
    assert (bar.open, bar.high, bar.low, bar.close) == (7990, 8050, 7950, 7950)
    assert bar.volume == 7016


def test_parse_ohlcv_variation_a_virgule_non_inversee() -> None:
    (bar,) = parse_ohlcv(_csv("05/01/2026;105;90;110;100;1\xa0234;1;0,50%"), "TEST")
    assert (bar.open, bar.low) == (100, 90)
    assert bar.volume == 1234


def test_parse_ohlcv_indice_non_inverse_et_volume_vide() -> None:
    ligne = "24/12/2026;475.96;475.8;479.77;475.96;;1238663875;-0.69%"
    (bar,) = parse_ohlcv(_csv(ligne), "BRVMC", bas_ouverture_inverses=False)
    assert (bar.open, bar.low) == (475.96, 475.8)
    assert bar.volume == 0


def test_parse_ohlcv_ignore_lignes_invalides() -> None:
    bars = parse_ohlcv(
        _csv(
            "BADDATE;1;1;1;1;1;1;0.00%",  # date invalide
            "20/07/2026;0;0;0;0;10;0;0.00%",  # cours nul, rejeté par le modèle
            "21/07/2026;120;100;110;90;10;1;0.00%",  # clôture au-dessus du plus haut
            "22/07/2026;105",  # ligne tronquée
            "23/07/2026;105;105;105;105;-;0;0.00%",  # sans échange
        ),
        "TEST",
    )
    assert [b.date for b in bars] == [date(2026, 7, 23)]
    assert bars[0].volume == 0


def test_ajuste_fractionnement_sonatel_une_seule_fois() -> None:
    bars = parse_ohlcv(
        _csv(
            "23/10/2026;43 800;42 500;43 800;42 500;17 096;737 692 400;4.29%",
            "26/10/2026;4 700;4 710;4 710;4 700;323 351;1 521 366 455;7.18%",
        ),
        "SNTS",
    )
    ajustees = ajuster_fractionnements(bars)
    assert [b.close for b in ajustees] == [4380, 4700]
    assert [b.volume for b in ajustees] == [170960, 323351]
    assert ajuster_fractionnements(ajustees) == ajustees
