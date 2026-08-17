"""Tests unitaires du parseur OHLCV (backfill) — sans réseau ni base."""
from __future__ import annotations

from brvm_scraper.backfill import parse_ohlcv


def test_parse_ohlcv_valide() -> None:
    csv_data = (
        b"Date,Open,High,Low,Close,Volume\n"
        b"1998-10-02,2200,2200,2200,2200,212490\n"
        b"2026-07-20,32000,32500,31900,32000,3745\n"
    )
    bars = parse_ohlcv(csv_data, "snts")
    assert len(bars) == 2
    assert bars[0].ticker == "SNTS"  # normalisé en majuscules
    assert bars[0].close == 2200
    assert bars[1].high == 32500


def test_parse_ohlcv_ignore_lignes_invalides() -> None:
    csv_data = (
        b"Date,Open,High,Low,Close,Volume\n"
        b"BADDATE,1,1,1,1,1\n"  # date invalide
        b"2026-07-20,0,0,0,0,10\n"  # close = 0 -> rejeté par le modèle
        b"2026-07-21,100,110,90,105,10\n"
    )
    bars = parse_ohlcv(csv_data, "TEST")
    assert len(bars) == 1
    assert bars[0].close == 105
