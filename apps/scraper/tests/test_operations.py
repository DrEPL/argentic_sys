"""Tests des opérations sur titre et de l'ajustement des séries."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime, timedelta

import pytest
from pymongo import MongoClient
from pymongo.database import Database

from brvm_scraper import MongoStore, backfill, config
from brvm_scraper.models import DailyBar
from brvm_scraper.operations import (
    ATTRIBUTION,
    EXCEPTIONNEL,
    FRACTIONNEMENT,
    Operation,
    ajuster,
    attribution,
    explique,
    fractionnement,
    lire_operation,
    ranger_operations,
    reunir_operations,
)

from .test_storage import needs_mongo


@pytest.fixture
def db() -> Iterator[Database]:
    client: MongoClient = MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=800)
    nom = "brvm_test_operations"
    client.drop_database(nom)
    yield client[nom]
    client.drop_database(nom)
    client.close()


def _avis(
    titre: str, effet: date | None, categorie: str = "stock_split", ticker: str = "TEST"
) -> dict:
    return {
        "ticker": ticker,
        "categorie": categorie,
        "titre": titre,
        "numero": "1-2017",
        "date_effet": datetime(effet.year, effet.month, effet.day) if effet else None,
    }


def _serie(debut: date, *valeurs: tuple[float, float]) -> list[DailyBar]:
    return [
        DailyBar(
            date=debut + timedelta(days=i),
            ticker="TEST",
            open=cours,
            high=cours,
            low=cours,
            close=cours,
            volume=volume,
        )
        for i, (cours, volume) in enumerate(valeurs)
    ]


def _lu(barres: list[DailyBar]) -> list[tuple[float, float]]:
    return [(b.close, b.volume) for b in barres]


# Titres réels des avis de la BRVM.
@pytest.mark.parametrize(
    ("titre", "categorie", "attendu"),
    [
        ("SODECI : 10 Actions nouvelles pour 01 action ancienne", "stock_split", (0.1, 10)),
        ("SUCRIVOIRE : Quatre (4) nouvelles actions pour une ancienne", "stock_split", (0.25, 4)),
        (" : Cinq (5) actons nouvelles pour une (1) ancienne", "stock_split", (0.2, 5)),
        ("BOA CI : 1 action nouvelle pour une action ancienne", "bonus_issue", (0.5, 2)),
        ("BOA CI : 9 actions nouvelles pour 41 anciennes", "bonus_issue", (0.82, 50 / 41)),
        ("BANK OF AFRICA ML", "bonus_issue", None),
        ("SONATEL SN : Valeur théorique", "theoretical_value_notice", None),
    ],
)
def test_rapport_lu_dans_le_titre(
    titre: str, categorie: str, attendu: tuple[float, float] | None
) -> None:
    operation = lire_operation(_avis(titre, date(2017, 6, 23), categorie))
    if attendu is None:
        assert operation is None
        return
    assert operation is not None
    assert (operation.facteur, operation.titres) == pytest.approx(attendu)


def test_droit_detache_deux_seances_avant_l_enregistrement() -> None:
    # Vendredi 23/06/2017, puis lundi 26/06/2017 : le week-end ne compte pas.
    for enregistrement, detachement in ((23, 21), (26, 22)):
        avis = _avis(
            "BOA : 1 action nouvelle pour 1 ancienne",
            date(2017, 6, enregistrement),
            "bonus_issue",
        )
        operation = lire_operation(avis)
        assert operation is not None and operation.date == date(2017, 6, detachement)
    assert lire_operation(_avis("BOA : 1 action pour 1", None, "bonus_issue")) is None


def test_operation_corrigee_a_la_main_remplace_l_avis() -> None:
    avis = _avis("SONATEL : dix (10) pour une (1)", date(2012, 11, 1), ticker="SNTS")
    recent = _avis("SONATEL : dix (10) pour une (1)", date(2026, 10, 26), ticker="SNTS")
    operations = reunir_operations([recent, avis])["SNTS"]
    assert [o.date for o in operations] == [date(2012, 11, 23), date(2026, 10, 26)]


def test_saut_explique_par_une_operation() -> None:
    assert explique(4700 / 43800, 0.1, 0.076)  # SONATEL, +7,3 % le jour du fractionnement
    assert not explique(1.02, 0.1, 0.076)  # la source a déjà ajusté
    assert not explique(0.95, 0.9, 0.076)  # variation normale d'une séance


def test_ajuste_cours_et_volumes_une_seule_fois() -> None:
    barres = _serie(date(2026, 10, 25), (43800, 17096), (4700, 323351))
    operations = [fractionnement(date(2026, 10, 26), 10)]
    ajustees = ajuster(barres, operations)
    assert _lu(ajustees) == [(4380, 170960), (4700, 323351)]
    assert ajuster(ajustees, operations) == ajustees


def test_volumes_oublies_par_la_source() -> None:
    # Cours déjà ajustés par la source, volumes laissés à l'ancien nombre de titres.
    barres = _serie(date(2017, 10, 24), (3500, 33), (3500, 107), (3550, 1200))
    operations = [
        attribution(date(2017, 10, 25), 1, 1),
        fractionnement(date(2017, 10, 26), 10),
    ]
    assert _lu(ajuster(barres, operations)) == [(3500, 660), (3500, 1070), (3550, 1200)]
    # BOA Mali : multiples de 1,5 arrondis à l'entier inférieur, déjà ajustés par la source.
    barres = _serie(date(2017, 10, 24), (3500, 1), (3500, 4), (3500, 6), (3550, 7))
    assert ajuster(barres, [attribution(date(2024, 8, 28), 1, 2)]) == barres
    # Des multiples de 10 : la source a tenu compte du fractionnement.
    barres = _serie(date(2017, 10, 24), (3500, 330), (3500, 1070), (3550, 1203))
    assert ajuster(barres, operations[1:]) == barres


def test_changement_de_source_pris_pour_date_du_saut() -> None:
    # ONATEL : la source n'ajuste ses cours qu'à partir du 05/02/2018, pour une opération d'août.
    barres = _serie(date(2018, 2, 4), (8100, 1327), (4050, 1988))
    operations = [Operation(date(2018, 8, 29), FRACTIONNEMENT, 0.5, 2)]
    assert _lu(ajuster(barres, operations)) == [(4050, 2654), (4050, 1988)]


def test_droit_detache_sans_effet_sur_les_volumes() -> None:
    barres = _serie(date(2026, 4, 23), (5505, 4890), (4175, 15996))
    ajustees = ajuster(barres, [Operation(date(2026, 4, 24), ATTRIBUTION, 0.8)])
    assert _lu(ajustees) == [(4404, 4890), (4175, 15996)]


def test_dividende_annuel_detache_le_meme_jour() -> None:
    # FILTISAC : seul le dividende exceptionnel est ajusté, le dividende annuel reste visible.
    barres = _serie(date(2025, 9, 25), (3760, 10), (2185, 20))
    operations = [Operation(date(2025, 9, 26), EXCEPTIONNEL, 0.85, saut=0.5408)]
    ajustees = ajuster(barres, operations)
    assert _lu(ajustees) == [(3196, 10), (2185, 20)]
    assert ajuster(ajustees, operations) == ajustees


@needs_mongo
def test_backfill_raccorde_l_ancien_depot_et_garde_le_boc(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    csv = (
        "\ufeffDate;Clôture;Plus bas;Plus haut;Ouverture;Volume Titres;Volume FCFA;Variation %\n"
        "02/11/2006;890;890;890;890;500;1;0,00%\n03/11/2006;900;900;900;900;700;1;1,00%\n"
    )
    monkeypatch.setattr(backfill, "discover_tickers", lambda _: {"SNTS": "snts.csv"})
    monkeypatch.setattr(backfill, "fetch_github", lambda *_: csv.encode())
    monkeypatch.setattr(
        backfill,
        "MongoStore",
        lambda collection: MongoStore(db_name=db.name, collection=collection),
    )
    db["corporate_events"].insert_one(
        _avis("SONATEL : dix (10) pour une (1)", date(2026, 10, 26), ticker="SNTS")
        | {"famille": "capital"}
    )
    cours = dict.fromkeys(("open", "high", "low", "close"), 8900.0)
    db["ohlcv_daily"].insert_many(
        [
            {"ticker": "SNTS", "date": datetime(2006, 10, 31), "volume": 3.0, **cours},
            {
                "ticker": "SNTS",
                "date": datetime(2006, 11, 3),
                "close": 901.0,
                "volume": 7.0,
                "source": {"key": "boc/2006/boc_20061103.pdf"},
            },
        ]
    )
    for _ in range(2):
        backfill.backfill(store_raw=False, verbose=False)
        barres = db["ohlcv_daily"].find({}, sort=[("date", 1)])
        assert [(b["close"], b["volume"]) for b in barres] == [(890, 30), (890, 500), (901, 7)]


@needs_mongo
def test_operations_rangees_pour_les_graphiques(db: Database) -> None:
    db["instruments"].insert_one({"ticker": "SNTS"})
    for _ in range(2):
        ranger_operations(db)
    fiche = db["instruments"].find_one({"ticker": "SNTS"})
    assert fiche is not None
    assert (fiche["operations"][0]["date"], fiche["operations"][0]["titres"]) == (
        datetime(2012, 11, 23),
        10,
    )
    assert db["instruments"].count_documents({}) == 1
