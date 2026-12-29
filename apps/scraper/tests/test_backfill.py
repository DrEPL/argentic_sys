"""Tests du backfill : parseur OHLCV et rangement d'une série (MongoDB requis)."""

from __future__ import annotations

from datetime import date, datetime

from brvm_scraper import DailyBar, MongoStore
from brvm_scraper.backfill import parse_ohlcv, ranger_serie

from .test_storage import needs_mongo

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
            "22/07/2026;105",  # ligne tronquée
            "23/07/2026;105;105;105;105;-;0;0.00%",  # sans échange
        ),
        "TEST",
    )
    assert [b.date for b in bars] == [date(2026, 7, 23)]
    assert bars[0].volume == 0


@needs_mongo
def test_serie_rangee_sans_ses_barres_douteuses() -> None:
    def doc(annee: int, jour: int, cloture: float, haut: float, cle: str) -> dict:
        cours = {"open": cloture, "high": haut, "low": cloture, "close": cloture, "volume": 5.0}
        date_ = datetime(annee, 1, jour)
        return {"ticker": "TEST", "date": date_, "source": {"key": cle}, **cours}

    def barre(jour: int, cours: float) -> DailyBar:
        valeurs = dict.fromkeys(("open", "high", "low", "close"), cours)
        return DailyBar(date=date(2026, 1, jour), ticker="TEST", volume=10, **valeurs)

    mongo = MongoStore(db_name="brvm_test_backfill", collection="ohlcv_daily")
    db = mongo.collection.database
    db.client.drop_database(db.name)
    mongo.collection.insert_many(
        [
            doc(2002, 7, 125, 116, "github/ancien.csv"),  # hors fourchette
            doc(2002, 8, 116, 116, "github/ancien.csv"),
            doc(2026, 7, 101, 101, "github/harzat/test.csv"),  # absente de la nouvelle série
            doc(2026, 9, 104, 104, "boc/20260109.pdf"),
        ]
    )
    serie = [barre(1, 100), barre(5, 100), barre(6, 900), barre(8, 102), barre(9, 103)]
    source = {"key": "github/harzat/test.csv"}
    for attendu in ((4, 3), (4, 2)):  # l'ancienne barre fausse n'est plus là au second passage
        assert ranger_serie(mongo, serie, source, set()) == attendu
        restantes = mongo.collection.find({}, sort=[("date", 1)])
        # Le 09/01, le cours du BOC est gardé.
        assert [b["close"] for b in restantes] == [116, 100, 102, 104]
        journal = db["lignes_ecartees"].find({}, sort=[("date", 1)])
        assert [(r["motif"], r["close"], r["source"]["key"]) for r in journal] == [
            ("hors_fourchette", 125, "github/ancien.csv"),
            ("jour_ferie", 100, "github/harzat/test.csv"),
            ("pointe_isolee", 900, "github/harzat/test.csv"),
        ]
    db.client.drop_database(db.name)
    mongo.close()
