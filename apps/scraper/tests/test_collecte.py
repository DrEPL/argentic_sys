"""Tests de la collecte du soir (les tests d'écriture nécessitent MongoDB)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import nullcontext
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from pymongo.database import Database

from brvm_scraper import DailyBar, StockQuote, config
from brvm_scraper.boc import (
    BOCUnavailableError,
    SansCours,
    SiteBRVMError,
    lire_actions,
    parse_entete,
)
from brvm_scraper.collecte import (
    CollecteError,
    _prolonger_series,
    _verifier_bulletin,
    collecter,
    collecter_seance,
    completer_haut_bas,
    derniere_collecte,
    jours_recents,
    seances_collectees,
    valider_cotations,
    verifier_historique,
)

from .test_storage import needs_mongo

FIXTURE = Path(__file__).parent / "fixtures" / "boc_20260716.pdf"
SEANCE = date(2026, 7, 16)


class FauxObjets:
    """Remplace MinIO."""

    def save_boc(self, day: date, pdf: bytes) -> str:
        return f"boc/{day:%Y%m%d}.pdf"

    def source(self, key: str) -> dict:
        return {"key": key}


def _quote(ticker: str = "TSTA", precedent: float = 100, cloture: float = 102) -> StockQuote:
    return StockQuote(
        date=SEANCE,
        ticker=ticker,
        nom="Test",
        cours_precedent=precedent,
        ouverture=precedent,
        cloture=cloture,
        variation_jour_pct=(cloture / precedent - 1) * 100,
        volume=10,
        valeur_transigee=1000,
        cours_reference=100,
        variation_annee_pct=0,
    )


@pytest.fixture
def db() -> Iterator[Database]:
    from pymongo import MongoClient

    client: MongoClient = MongoClient(config.MONGO_URI)
    nom = "brvm_test_collecte"
    client.drop_database(nom)
    yield client[nom]
    client.drop_database(nom)
    client.close()


def test_entete_du_bulletin() -> None:
    jour, indices = parse_entete(FIXTURE.read_bytes())
    assert jour == SEANCE
    assert indices == {
        "BRVMC": 479.92,
        "BRVM30": 228.34,
        "BRVMPR": 175.23,
        "BRVMPA": 364.82,
        "BRVM-TEL": 112.06,
        "BRVM-CD": 194.15,
        "BRVM-SF": 232.96,
        "BRVM-CB": 281.87,
        "BRVM-IN": 223.05,
        "BRVM-EN": 162.73,
        "BRVM-SP": 216.0,
    }


def test_renvoi_sans_table_de_caracteres(monkeypatch: pytest.MonkeyPatch) -> None:
    # Bulletin du 30/12/2026 : le renvoi « (**) » de deux indices n'est pas traduit.
    texte = (
        "mercredi 30 décembre 2026\n"
        "BRVM-PRESTIGE 12 187,34 1,31 % 29,87 %\n"
        "BRVM-PRINCIPAL (cid:11)(cid:13)(cid:13)(cid:12) 36 327,78 0,64 % 50,60 %\n"
        "BRVM - CONSOMMATION DE BASE (cid:11)(cid:13)(cid:13)(cid:12) 9 242,78 -0,80 % 12,36 %\n"
    )
    pdf = SimpleNamespace(pages=[SimpleNamespace(extract_text=lambda: texte)])
    monkeypatch.setattr("brvm_scraper.boc.pdfplumber.open", lambda _: nullcontext(pdf))
    assert parse_entete(b"") == (
        date(2026, 12, 30),
        {"BRVMPR": 187.34, "BRVMPA": 327.78, "BRVM-CB": 242.78},
    )


def test_jours_recents_hors_week_end() -> None:
    jours = jours_recents(date(2026, 7, 21))
    assert len(jours) == 11
    assert jours[-4:] == [
        date(2026, 7, 16),
        date(2026, 7, 17),
        date(2026, 7, 20),
        date(2026, 7, 21),
    ]
    # Le samedi, on cherche encore le bulletin du vendredi.
    assert jours_recents(date(2026, 7, 18))[-1] == date(2026, 7, 17)


@pytest.mark.parametrize("derniere", [None, date(2026, 5, 1)])
def test_historique_absent_ou_trop_ancien_refuse(derniere: date | None) -> None:
    with pytest.raises(CollecteError, match="backfill"):
        verifier_historique(derniere, SEANCE)


def test_lignes_ecartees_avec_motif() -> None:
    incoherente = _quote("TSTB").model_copy(update={"variation_jour_pct": 9.0})
    valides, journal = valider_cotations([_quote(), incoherente, _quote("TSTC", 100, 150)])
    assert [q.ticker for q in valides] == ["TSTA"]
    assert journal["TSTB"][0]["motif"] == "variation_incoherente"
    assert journal["TSTC"][0]["motif"] == "saut_excessif"


@needs_mongo
def test_bulletin_refuse(db: Database) -> None:
    pdf = FIXTURE.read_bytes()
    with pytest.raises(CollecteError, match="date imprimée"):
        _verifier_bulletin(db, pdf, [_quote()], date(2026, 7, 17))

    veille = datetime(2026, 7, 15)
    db["market_data"].insert_many(
        [{"ticker": f"T{i}", "date": veille, "cloture": 1.0, "volume": 1.0} for i in range(10)]
    )
    with pytest.raises(CollecteError, match="mise en page"):
        _verifier_bulletin(db, pdf, [_quote()], SEANCE)

    db["market_data"].delete_many({})
    db["market_data"].insert_one(
        {"ticker": "TSTA", "date": veille, "cloture": 102.0, "volume": 10.0}
    )
    with pytest.raises(CollecteError, match="copie exacte"):
        _verifier_bulletin(db, pdf, [_quote()], SEANCE)


@needs_mongo
def test_collecte_idempotente(db: Database) -> None:
    pdf = FIXTURE.read_bytes()
    db["corporate_events"].insert_one({"ticker": "SIBC", "emetteur": "SIB"})
    premier = collecter_seance(db, FauxObjets(), SEANCE, pdf)  # ty: ignore[invalid-argument-type]
    collections = (
        "market_data",
        "ohlcv_daily",
        "indices_daily",
        "bonds",
        "data_quality",
        "dividends",
    )
    tailles = {c: db[c].count_documents({}) for c in collections}
    assert premier["cotations"] == tailles["ohlcv_daily"] == 47
    assert tailles["indices_daily"] == 11 and tailles["bonds"] > 100
    assert premier["ecart_capitalisation"] is None  # aucun nombre de titres en base
    # Seul l'émetteur connu des avis a sa fiche ; les quatre autres annonces sont à vérifier.
    assert tailles["dividends"] == 1 and len(premier["dividendes_a_verifier"]) == 4

    assert collecter_seance(db, FauxObjets(), SEANCE, pdf) == premier  # ty: ignore[invalid-argument-type]
    assert {c: db[c].count_documents({}) for c in collections} == tailles
    barre = db["ohlcv_daily"].find_one({"ticker": "NTLC"})
    assert barre is not None and barre["haut_bas_fiable"] is False
    fiche = db["instruments"].find_one({"ticker": "NTLC"})
    assert fiche is not None and fiche["secteur"] == "CONSOMMATION DE BASE"


@needs_mongo
def test_titre_suspendu_journalise(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    pdf = FIXTURE.read_bytes()
    quotes, _ = lire_actions(pdf, SEANCE)
    lues = ([q for q in quotes if q.ticker != "SEMC"], {"SEMC": SansCours("suspendu", 1500.0)})
    monkeypatch.setattr("brvm_scraper.collecte.lire_actions", lambda pdf, day: lues)
    db["instruments"].insert_many([{"ticker": q.ticker, "nombre_actions": 1} for q in quotes])
    bilan = collecter_seance(db, FauxObjets(), SEANCE, pdf)  # ty: ignore[invalid-argument-type]
    # Le titre suspendu compte dans la capitalisation, à son dernier cours.
    ecart = f"{18_488_207_038_541 - round(sum(q.cloture for q in quotes)):+,}".replace(",", " ")
    assert bilan["ecart_capitalisation"].startswith(f"écart de {ecart} FCFA")
    assert bilan["cotations"] == 46 and bilan["anomalies"] == {"SEMC": ["suspendu"]}
    note = db["data_quality"].find_one({"ticker": "SEMC"})
    assert note is not None and note["journal"][0]["motif"] == "suspendu"
    assert db["ohlcv_daily"].find_one({"ticker": "SEMC"}) is None


@needs_mongo
def test_rupture_de_serie_non_prolongee(db: Database) -> None:
    # Fractionnement non répercuté : la série est à 1000, le BOC repart de 100.
    db["ohlcv_daily"].insert_one({"ticker": "TSTA", "date": datetime(2026, 7, 15), "close": 1000.0})
    journal: dict = {}
    assert _prolonger_series(db, [_quote()], SEANCE, {}, journal) == 0
    assert journal["TSTA"][0]["motif"] == "rupture_de_serie"


@needs_mongo
@pytest.mark.parametrize(
    ("veille", "dividende", "motif"),
    [
        (120.0, None, "saut_inexplique"),
        (120.0, 20.0, "ecart_cours_precedent"),
        (180.0, 80.0, "ecart_cours_precedent"),  # un gros dividende n'est pas un fractionnement
    ],
)
def test_saut_de_cours_sans_avis_signale(
    db: Database, veille: float, dividende: float | None, motif: str
) -> None:
    db["ohlcv_daily"].insert_one({"ticker": "TSTA", "date": datetime(2026, 7, 15), "close": veille})
    quote = _quote().model_copy(update={"dernier_dividende_net": dividende})
    journal: dict = {}
    assert _prolonger_series(db, [quote], SEANCE, {}, journal) == 1
    assert [a["motif"] for a in journal["TSTA"]] == [motif]


@needs_mongo
def test_fractionnement_annonce_ajuste_la_serie(db: Database) -> None:
    db["corporate_events"].insert_one(
        {
            "ticker": "TSTA",
            "famille": "capital",
            "categorie": "stock_split",
            "titre": "TEST : dix (10) actions nouvelles pour une (1) action ancienne",
            "numero": "1-2026",
            "date_effet": datetime(2026, 7, 16),
        }
    )
    cours = dict.fromkeys(("open", "high", "low", "close"), 1000.0)
    db["ohlcv_daily"].insert_one(
        {"ticker": "TSTA", "date": datetime(2026, 7, 15), "volume": 3.0, **cours}
    )
    db["indicators"].insert_one({"ticker": "TSTA", "date": datetime(2026, 7, 15)})
    for _ in range(2):  # une séance refaite n'ajuste pas la série deux fois
        journal: dict = {}
        assert _prolonger_series(db, [_quote()], SEANCE, {}, journal) == 1
        barres = list(db["ohlcv_daily"].find({"ticker": "TSTA"}, sort=[("date", 1)]))
        assert [(b["close"], b["volume"]) for b in barres] == [(100, 30), (102, 10)]
    assert db["indicators"].count_documents({}) == 0


@needs_mongo
def test_boc_garde_le_haut_bas_connu(db: Database) -> None:
    db["ohlcv_daily"].insert_one(
        {
            "ticker": "TSTA",
            "date": datetime(2026, 7, 16),
            "open": 100.0,
            "high": 105.0,
            "low": 99.0,
            "close": 101.0,
            "volume": 5.0,
        }
    )
    _prolonger_series(db, [_quote()], SEANCE, {}, {})
    barre = db["ohlcv_daily"].find_one({"ticker": "TSTA"})
    assert barre is not None
    assert (barre["high"], barre["low"], barre["close"], barre["volume"]) == (105, 99, 102, 10)
    assert barre["haut_bas_fiable"] is True


@needs_mongo
def test_haut_bas_complete_si_cloture_concordante(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    for ticker, cloture in (("TSTA", 102.0), ("TSTB", 80.0)):
        db["ohlcv_daily"].insert_one(
            {
                "ticker": ticker,
                "date": datetime(2026, 7, 16),
                "open": 100.0,
                "high": 102.0,
                "low": 100.0,
                "close": cloture,
                "volume": 1.0,
                "haut_bas_fiable": False,
            }
        )
    registre = {"TSTA": "", "TSTB": ""}
    monkeypatch.setattr("brvm_scraper.collecte.discover_tickers", lambda s: registre)
    monkeypatch.setattr("brvm_scraper.collecte.fetch_github", lambda path, s: b"x")
    monkeypatch.setattr(
        "brvm_scraper.collecte.parse_ohlcv",
        lambda blob, t: [
            DailyBar(date=SEANCE, ticker=t, open=100, high=106, low=98, close=102, volume=1)
        ],
    )
    assert completer_haut_bas(db, SEANCE) == 1
    barre = db["ohlcv_daily"].find_one({"ticker": "TSTA"})
    assert barre is not None and (barre["high"], barre["low"]) == (106, 98)


@needs_mongo
def test_indice_un_jour_ferie_ne_compte_pas(db: Database) -> None:
    assert derniere_collecte(db, date(2026, 12, 28)) is None
    db["ohlcv_daily"].insert_one({"ticker": "TSTA", "date": datetime(2026, 12, 24)})
    db["indices_daily"].insert_many(
        [{"ticker": "BRVMC", "date": datetime(2026, 12, j)} for j in (24, 25)]
    )
    assert derniere_collecte(db, date(2026, 12, 28)) == date(2026, 12, 24)


@needs_mongo
def test_bulletin_en_retard_repris_plus_tard(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    # Le 16 paraît, le 15 manque ; au passage suivant, le 15 est repris et le 16 n'est pas refait.
    veille, parus, faits = date(2026, 7, 15), {SEANCE}, []

    def fetch(jour: date) -> bytes:
        if jour not in parus:
            raise BOCUnavailableError(str(jour))
        return b""

    def ranger(base: Database, objets: object, jour: date, pdf: bytes) -> dict:
        faits.append(jour)
        base["indices_daily"].update_one(
            {"ticker": "BRVMC", "date": datetime(jour.year, jour.month, jour.day)},
            {"$set": {"source": {"key": f"boc/{jour:%Y%m%d}.pdf"}}},
            upsert=True,
        )
        return {"seance": jour.isoformat()}

    module = "brvm_scraper.collecte"
    monkeypatch.setattr(f"{module}.MONGO_DB", db.name)
    monkeypatch.setattr(f"{module}.ObjectStore", FauxObjets)
    monkeypatch.setattr(f"{module}.fetch_boc", fetch)
    monkeypatch.setattr(f"{module}.collecter_seance", ranger)
    # Historique venu du backfill, point d'indice du 15 compris : le BOC reste à collecter.
    for collection, ticker in (("ohlcv_daily", "TSTA"), ("indices_daily", "BRVMC")):
        db[collection].insert_many(
            [
                {"ticker": ticker, "date": datetime(2026, 7, j), "source": {"key": "github/x"}}
                for j in (14, 15)
            ]
        )

    bilan = collecter(SEANCE)
    assert bilan["disponibles"] == ["2026-07-16"] and "2026-07-15" in bilan["en_attente"]
    assert bilan["panne"] is None
    parus.add(veille)
    bilan = collecter(SEANCE)
    assert faits == [SEANCE, veille]
    assert bilan["disponibles"] == ["2026-07-15", "2026-07-16"]


@needs_mongo
def test_jour_ferie_n_est_pas_un_bulletin_en_retard(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fetch(jour: date) -> bytes:
        raise BOCUnavailableError(str(jour))

    module = "brvm_scraper.collecte"
    monkeypatch.setattr(f"{module}.MONGO_DB", db.name)
    monkeypatch.setattr(f"{module}.ObjectStore", FauxObjets)
    monkeypatch.setattr(f"{module}.fetch_boc", fetch)
    for collection, ticker in (("ohlcv_daily", "TSTA"), ("indices_daily", "BRVMC")):
        db[collection].insert_one({"ticker": ticker, "date": datetime(2026, 8, 24)})
    db["corporate_events"].insert_one(
        {
            "categorie": "market_closed",
            "titre": "Avis : Rappel, mardi 25 août 2026, jour férié",
            "published_at": datetime(2026, 8, 21),
        }
    )
    attendus = [f"2026-08-{j}" for j in (13, 14, 17, 18, 19, 20, 21, 24, 26, 27)]
    assert collecter(date(2026, 8, 27))["en_attente"] == attendus


@needs_mongo
def test_panne_du_site_arrete_la_recherche(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    demandes = []

    def fetch(jour: date) -> bytes:
        demandes.append(jour)
        raise SiteBRVMError("code HTTP 503")

    module = "brvm_scraper.collecte"
    monkeypatch.setattr(f"{module}.MONGO_DB", db.name)
    monkeypatch.setattr(f"{module}.ObjectStore", FauxObjets)
    monkeypatch.setattr(f"{module}.fetch_boc", fetch)
    for collection, ticker in (("ohlcv_daily", "TSTA"), ("indices_daily", "BRVMC")):
        db[collection].insert_one({"ticker": ticker, "date": datetime(2026, 7, 15)})

    bilan = collecter(SEANCE)
    assert bilan["panne"] == "code HTTP 503" and len(demandes) == 2
    assert bilan["en_attente"] == []  # rien ne permet de dire que ces bulletins sont absents


@needs_mongo
def test_point_du_backfill_ne_vaut_pas_boc(db: Database) -> None:
    db["indices_daily"].insert_one(
        {"ticker": "BRVMC", "date": datetime(2026, 7, 16), "source": {"key": "github/x"}}
    )
    assert seances_collectees(db, [SEANCE]) == set()
