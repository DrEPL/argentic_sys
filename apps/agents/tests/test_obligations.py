"""Tests de la note de risque des obligations sur des emprunts fictifs."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime
from typing import Any

import pytest
from brvm_scraper.models import Bond
from brvm_scraper.notations import lire_fichier
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from brvm_agents.config import MONGO_URI
from brvm_agents.obligations import (
    COLLECTION,
    ETATS,
    GARANTS,
    INSTITUTIONS,
    INTERNATIONALES,
    NIVEAUX,
    REGIONALES,
    _rang,
    convertir,
    niveau,
    noter,
    noter_et_stocker,
    retenir,
    risque_defaut,
    vie_moyenne,
)

NOM_BASE = "brvm_test_obligations"
SEANCE = datetime(2026, 12, 29)


def _note(emetteur: str, agence: str, lettres: str, **champs: Any) -> dict[str, Any]:
    base = {"echelle": None, "date": datetime(2026, 9, 1)}
    return {"emetteur": emetteur, "agence": agence, "long_terme": lettres} | base | champs


CIV, SEN = "Côte d'Ivoire", "Sénégal"
NOTES = {
    CIV: [_note(CIV, "S&P", "BB"), _note(CIV, "Moody's", "Ba2")],
    SEN: [
        _note(SEN, "Bloomfield", "BBB+", echelle="monnaie locale"),
        _note(SEN, "S&P", "CCC", echelle="monnaie locale"),
        _note(SEN, "S&P", "CC", echelle="devises", date=datetime(2026, 10, 1)),
    ],
}


def _bond(**champs: Any) -> Bond:
    base: dict[str, Any] = {
        "date": SEANCE,
        "code": "TPCI.O1",
        "titre": "TPCI 6% 2020-2029",
        "type": "souveraine",
        "emetteur": CIV,
        "taux_coupon_pct": 6,
        "valeur_nominale": 10_000,
        "periode": "A",
        "prochain_coupon": date(2027, 12, 29),
        "amortissement": "IF",
        "echeance": date(2029, 12, 28),
    }
    return Bond(**base | champs)


def test_notes_du_fichier_reconnues() -> None:
    notes = lire_fichier()
    assert all(0 <= _rang(n) < len(NIVEAUX) for n in notes)
    # Une note régionale ne sert que si l'État de l'émetteur est connu.
    connus = {n["emetteur"] for n in notes}
    assert set(GARANTS.values()) | INSTITUTIONS <= connus
    assert set(ETATS.values()) <= connus
    assert set(REGIONALES.values()) <= set(NIVEAUX)
    fonds = {n["emetteur"].split(".")[0] for n in notes if n["emetteur"].startswith("F")}
    assert {f for f in fonds if f.isupper()} - {"FAGACE", "FTSC"} <= set(ETATS)


@pytest.mark.parametrize(
    ("agence", "lettres", "attendu"),
    [
        ("S&P", "BB-", "BB-"),
        ("Fitch", "RD", "D"),
        ("Moody's", "Caa2", "CCC"),
        ("Moody's", "Ca", "CC"),
        ("Bloomfield", "AAA", "BB"),
        ("GCR", "BBB-", "B"),
    ],
)
def test_echelles_des_agences(agence: str, lettres: str, attendu: str) -> None:
    assert NIVEAUX[_rang(_note("X", agence, lettres))] == attendu


def test_notes_retenues() -> None:
    # Monnaie locale avant devises, même plus ancienne ; l'agence régionale ne compte pas.
    assert [n["long_terme"] for n in retenir(NOTES[SEN], SEANCE)] == ["CCC"]
    ancienne = _note("X", "Fitch", "B", date=datetime(2024, 1, 1))
    recente = _note("X", "S&P", "BB")
    assert retenir([ancienne, recente], SEANCE) == [recente]
    assert retenir([ancienne], SEANCE) == [ancienne]  # rien de plus récent
    relevee = _note("X", "Fitch", "B+", date=datetime(2026, 1, 1))
    assert retenir([relevee, ancienne], SEANCE) == [relevee]


def test_niveau_du_milieu() -> None:
    trois = [_note("X", a, n) for a, n in zip(INTERNATIONALES, ("B+", "B3", "BB"), strict=True)]
    assert niveau("X", NOTES, trois, SEANCE) == "B+"
    assert niveau("X", NOTES, trois[:2], SEANCE) == "B-"  # la moins bonne des deux


def test_note_regionale_plafonnee_par_l_etat() -> None:
    aaa = [_note("SNTS", "GCR", "AAA")]
    assert niveau("SNTS", NOTES, aaa, SEANCE) == "B-"  # deux crans au-dessus du Sénégal (CCC)
    assert niveau("ECOC", NOTES, aaa, SEANCE) == "BB"  # équivalence de AAA, sous le plafond
    assert niveau("AFINHAB", {}, aaa, SEANCE) == "BB"  # institution régionale : pas de plafond
    assert niveau("INCONNU", NOTES, aaa, SEANCE) is None


def test_risque_de_defaut() -> None:
    # Valeurs de l'étude de S&P, puis moyenne entre deux durées.
    assert risque_defaut("BB", 5) == pytest.approx(2.04)
    assert risque_defaut("CCC", 1) == pytest.approx(13.19)
    assert risque_defaut("B", 2) == pytest.approx((1.59 + 5.02) / 2)
    for annees in (0.2, 1, 3, 7, 12):
        risques = [risque_defaut(n, annees) for n in NIVEAUX]
        assert risques == sorted(risques) and risques[-1] == 100
    for lettres in ("BBB", "B-", "CCC-"):
        risques = [risque_defaut(lettres, a) for a in (0.1, 0.5, 1, 2, 4, 8)]
        assert risques == sorted(risques)


def test_conversion_en_note() -> None:
    assert [convertir(r) for r in (0, 0.1, 40, 100)] == pytest.approx([100, 100, 0, 0])
    assert convertir(2) == pytest.approx(50)  # à mi-chemin entre 0,1 et 40 en proportion


def test_vie_moyenne() -> None:
    in_fine = _bond()
    assert vie_moyenne(in_fine, date(2029, 12, 28)) == pytest.approx(3, abs=0.01)
    # Rendu par tiers chaque année : deux ans en moyenne.
    constant = _bond(amortissement="AC", valeur_nominale=6_000)
    assert vie_moyenne(constant, date(2029, 12, 28)) == pytest.approx(2, abs=0.01)
    # Sans échéancier, tout le capital est supposé rendu à la fin.
    assert vie_moyenne(_bond(periode=None), date(2029, 12, 28)) == pytest.approx(3, abs=0.01)


def test_note_et_detail() -> None:
    fiche = noter(_bond(), NOTES, SEANCE)
    assert (fiche["niveau"], fiche["origine"], fiche["motif"]) == ("BB", "emetteur", None)
    assert fiche["risque_defaut_pct"] == pytest.approx(1.30, abs=0.01)
    assert fiche["note"] == round(convertir(1.30), 1)
    assert [a["agence"] for a in fiche["agences"]] == ["Moody's", "S&P"]
    assert fiche["note_ancienne"] is False


def test_note_de_l_obligation_ou_du_garant() -> None:
    fonds = _bond(code="FSNLC.O1", emetteur="FSNLC", type="fctc")
    ancienne = {"FSNLC.O1": [_note("FSNLC.O1", "GCR", "AAA", date=datetime(2024, 8, 1))]}
    fiche = noter(fonds, NOTES | ancienne, SEANCE)
    assert (fiche["niveau"], fiche["origine"], fiche["note_ancienne"]) == ("B-", "obligation", True)

    garantie = _bond(code="SWAS.O1", emetteur="Swami Agri", type="entreprise")
    garant = {"FAGACE": [_note("FAGACE", "GCR", "AA+"), _note("FAGACE", "Bloomfield", "A+")]}
    fiche = noter(garantie, NOTES | garant, SEANCE)
    assert (fiche["niveau"], fiche["origine"]) == ("B+", "garant")


@pytest.mark.parametrize(
    ("champs", "motif"),
    [
        ({"echeance": None}, "echeance_inconnue"),
        ({"echeance": date(2027, 1, 20)}, "proche_echeance"),
        ({"emetteur": "FCAGS", "code": "FCAGS.O1"}, "sans_note_agence"),
        ({"emetteur": "NOUVEAU", "code": "NOUVEAU.O1"}, "etat_inconnu"),
    ],
)
def test_obligation_sans_note(champs: dict[str, Any], motif: str) -> None:
    notes = NOTES | {"NOUVEAU": [_note("NOUVEAU", "GCR", "AA")]}
    assert noter(_bond(**champs), notes, SEANCE) == {"note": None, "motif": motif}


@pytest.fixture
def db() -> Iterator[Database]:
    client: MongoClient = MongoClient(MONGO_URI, serverSelectionTimeoutMS=800)
    try:
        client.drop_database(NOM_BASE)
    except PyMongoError:
        pytest.skip("MongoDB non disponible")
    yield client[NOM_BASE]
    client.drop_database(NOM_BASE)
    client.close()


def test_obligations_notees_et_rangees(db: Database) -> None:
    veille = datetime(2026, 12, 28)
    db["notations"].insert_many([dict(n) for notes in NOTES.values() for n in notes])
    # Une note publiée après la séance n'est pas encore connue.
    db["notations"].insert_one(_note(CIV, "Fitch", "CCC", date=datetime(2026, 12, 30)))

    def ranger(code: str, jour: datetime, **champs: Any) -> None:
        doc = _bond(code=code, **champs).model_dump() | {"date": jour}
        for champ in ("echeance", "prochain_coupon"):
            doc[champ] = datetime.combine(doc[champ], datetime.min.time())
        db["bonds"].insert_one(doc)

    for jour, volume in ((veille, 10), (SEANCE, None)):
        ranger("EOS.O1", jour, emetteur=SEN)
        ranger("TPCI.O1", jour, volume=volume, duration_modifiee=2.7)
        ranger("FCAGS.O1", jour, emetteur="FCAGS", type="fctc")
    noter_et_stocker(db, veille)
    fiches = noter_et_stocker(db, SEANCE)
    assert [f["code"] for f in fiches] == ["TPCI.O1", "EOS.O1", "FCAGS.O1"]
    assert fiches[0]["niveau"] == "BB"

    lignes = list(db[COLLECTION].find({"date": SEANCE}).sort("code", 1))
    assert [ligne["note"] is None for ligne in lignes] == [False, True, False]
    ivoirienne = lignes[2]
    assert (ivoirienne["seances_suivies"], ivoirienne["seances_echangees"]) == (2, 1)
    assert ivoirienne["sensibilite_taux"] == 2.7
    assert ivoirienne["echeance"] == datetime(2029, 12, 28)

    # Refait à l'identique : rien ne change. Une obligation retirée du bulletin perd sa note.
    noter_et_stocker(db, SEANCE)
    assert list(db[COLLECTION].find({"date": SEANCE}).sort("code", 1)) == lignes
    db["bonds"].delete_one({"code": "EOS.O1", "date": SEANCE})
    noter_et_stocker(db, SEANCE)
    assert db[COLLECTION].distinct("code", {"date": SEANCE}) == ["FCAGS.O1", "TPCI.O1"]
    assert len(db[COLLECTION].distinct("code", {"date": veille})) == 3
