"""Tests de l'échéancier, du rendement et de la duration des obligations."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime
from typing import Any

import pytest
from pymongo import MongoClient
from pymongo.database import Database

from brvm_scraper import config
from brvm_scraper.models import Bond
from brvm_scraper.rendement import calculer, completer, echeance, echeancier

from .test_storage import needs_mongo


@pytest.fixture
def db() -> Iterator[Database]:
    client: MongoClient = MongoClient(config.MONGO_URI)
    nom = "brvm_test_rendement"
    client.drop_database(nom)
    yield client[nom]
    client.drop_database(nom)
    client.close()


def _bond(**champs: Any) -> Bond:
    base: dict[str, Any] = {
        "date": date(2026, 7, 16),
        "code": "TEST.O1",
        "titre": "TPBF 6,50% 2019-2027",
        "type": "souveraine",
        "taux_coupon_pct": 6.5,
        "maturite": 2027,
        "valeur_nominale": 10_000,
        "cours_reference": 10_000,
        "coupon_couru": 0,
        "periode": "S",
        "prochain_coupon": date(2020, 4, 8),
        "amortissement": "ACD",
    }
    return Bond(**base | champs)


def test_echeancier_conforme_a_la_note_d_information() -> None:
    # TPBF 6,50 % 2019-2027 : jouissance le 08/10/2019, quatre semestres de différé puis douze
    # remboursements égaux, 2 437,5 puis 203,125 millions d'intérêts pour 75 milliards.
    bond = _bond(date=date(2019, 11, 1))
    fin = date(2027, 10, 8)
    assert echeance(bond) == fin
    flux = echeancier(bond, fin)
    assert [jour for jour, _, _ in flux[:2]] == [date(2020, 4, 8), date(2020, 10, 8)]
    assert [capital for _, _, capital in flux] == [0] * 4 + [pytest.approx(10_000 / 12)] * 12
    assert (flux[0][1], flux[-1][1]) == (pytest.approx(325), pytest.approx(325 / 12))


def test_premier_coupon_departage_les_semestres() -> None:
    bond = _bond(prochain_coupon=date(2026, 10, 8))
    assert echeance(bond, date(2020, 1, 15)) == date(2027, 7, 15)
    assert echeance(bond, date(2020, 7, 15)) == date(2027, 7, 15)  # coté après le premier coupon
    assert echeance(bond.model_copy(update={"titre": "TPBF 6,50%"})) is None
    # Encore coté après l'année du titre : le prochain coupon est le dernier.
    tardif = _bond(periode="A", prochain_coupon=date(2028, 1, 10))
    assert echeance(tardif) == date(2028, 1, 10)


def test_date_connue_par_le_fichier() -> None:
    # TPCI 6,25 % 2017-2029 : jouissance le 31/03/2017 d'après la note d'information.
    bond = _bond(code="TPCI.O24", titre="TPCI 6.25% 2017-2029", prochain_coupon=date(2026, 9, 30))
    assert echeance(bond) == date(2029, 3, 31)


def test_tranches_des_fiches() -> None:
    # État du Mali 6,55 % 2024-2031 : trois ans de différé, puis quatre tranches égales.
    mali = {"code": "EOM.O15", "periode": "A", "prochain_coupon": date(2026, 10, 24)}
    flux = echeancier(_bond(**mali), date(2031, 10, 24))
    assert [capital for _, _, capital in flux] == pytest.approx([0, 0] + [2_500] * 4)
    # FCTC Senelec senior : 5 % du capital par semestre, puis deux fois 30 %.
    fctc = {"code": "FSNLC.O1", "type": "fctc", "valeur_nominale": 9_000}
    flux = echeancier(_bond(**fctc | {"prochain_coupon": date(2027, 5, 12)}), date(2030, 11, 12))
    assert [capital for _, _, capital in flux] == pytest.approx([500] * 6 + [3_000] * 2)


@pytest.mark.parametrize(
    ("champs", "capitaux"),
    [
        ({"amortissement": "IF"}, [0, 0, 10_000]),
        # Nominal déjà réduit, ou différé terminé : le capital est rendu dès le prochain coupon.
        ({"valeur_nominale": 6_000}, [2_000] * 3),
        ({}, [pytest.approx(10_000 / 3)] * 3),
        # Émis en 2025, premier remboursement en 2028, sauf pour un FCTC marqué AC.
        ({"titre": "TPCI 6% 2025-2029"}, [0, 5_000, 5_000]),
        (
            {"titre": "FCTC 6% 2025-2029", "type": "fctc", "amortissement": "AC"},
            [pytest.approx(10_000 / 3)] * 3,
        ),
    ],
)
def test_remboursements_restants(champs: dict[str, Any], capitaux: list[Any]) -> None:
    commun = {"maturite": 2029, "periode": "A", "prochain_coupon": date(2027, 4, 5)}
    flux = echeancier(_bond(**commun | champs), date(2029, 4, 5))
    assert [capital for _, _, capital in flux] == capitaux


def test_rendement_et_duration() -> None:
    # Au pair, un coupon annuel de 6 % rapporte 6 %.
    champs = {
        "date": date(2026, 1, 1),
        "taux_coupon_pct": 6,
        "periode": "A",
        "prochain_coupon": date(2027, 1, 1),
        "amortissement": "IF",
    }
    bond, fin = _bond(**champs), date(2028, 1, 1)
    # 600 dans un an, 10 600 dans deux : (600 / 1,06 + 2 × 10 600 / 1,06²) / 10 000 = 1,94 an.
    attendu = {"rendement_pct": 6.0, "duration": 1.94, "duration_modifiee": 1.83}
    assert calculer(bond, fin) == attendu

    # Un cours plus bas rapporte plus ; un coupon détaché ne revient plus à l'acheteur.
    decote = calculer(bond.model_copy(update={"cours_reference": 9_500.0}), fin)
    assert decote["rendement_pct"] == pytest.approx(8.84, abs=0.01)
    veille = {"date": date(2026, 12, 31), "coupon_couru": 598.4, "ex_coupon": True}
    assert calculer(_bond(**champs | veille), fin)["rendement_pct"] == pytest.approx(5.98, abs=0.01)

    # Taux variable : le coupon annoncé se répète.
    variable = {"taux_coupon_pct": None, "coupon_net": 600}
    assert calculer(_bond(**champs | variable), fin) == attendu


@pytest.mark.parametrize(
    "champs", [{"cours_reference": None}, {"date": date(2028, 1, 1)}, {"date": date(2027, 12, 15)}]
)
def test_rendement_non_calcule(champs: dict[str, Any]) -> None:
    fin = date(2028, 1, 1)
    assert calculer(_bond(**{"prochain_coupon": fin} | champs), fin) == {}


@needs_mongo
def test_completer_lit_la_premiere_cotation(db: Database) -> None:
    premiere = {"date": datetime(2020, 2, 3), "prochain_coupon": datetime(2020, 7, 15)}
    db["bonds"].insert_one({"code": "TEST.O1"} | premiere)
    sans_titre = _bond(code="TEST.O2", titre="TPNE 6,30% 2", maturite=None)
    fiche, vide = completer(db, [_bond(prochain_coupon=date(2027, 1, 15)), sans_titre])
    assert fiche.echeance == date(2027, 7, 15) and fiche.rendement_pct is not None
    assert vide == sans_titre
