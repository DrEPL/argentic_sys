"""Tests de la prévision de volatilité sur des cours simulés."""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np
import pandas as pd
import pytest
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

from brvm_agents.config import MONGO_URI
from brvm_agents.volatilite import (
    CALIBRATIONS,
    COLLECTION,
    HORIZONS,
    ajuster_garch,
    evaluer,
    prevoir,
    prevoir_et_stocker,
    rejouer,
)

NOM_BASE = "brvm_test_volatilite"
JOURS = pd.bdate_range(end="2026-12-24", periods=600)


def _simuler(seances: int, alpha: float, persistance: float, graine: int) -> np.ndarray:
    """Rendements d'un GARCH(1,1) de volatilité journalière moyenne 2 %."""
    hasard = np.random.default_rng(graine).standard_normal(seances)
    moyenne = variance = 0.02**2
    rendements = np.empty(seances)
    for i, z in enumerate(hasard):
        rendements[i] = np.sqrt(variance) * z
        variance = (
            (1 - persistance) * moyenne
            + alpha * rendements[i] ** 2
            + (persistance - alpha) * variance
        )
    return rendements


def _cours(rendements: np.ndarray, jours: pd.DatetimeIndex = JOURS) -> pd.Series:
    return pd.Series(1000 * np.exp(np.cumsum(rendements)), index=jours)


def test_garch_retrouve_les_parametres_simules() -> None:
    rendements = np.column_stack([_simuler(4000, 0.2, 0.9, graine) for graine in range(5)])
    moyenne, _, persistance = ajuster_garch(rendements**2)
    assert np.sqrt(moyenne) == pytest.approx([0.02] * 5, rel=0.15)
    assert np.abs(persistance - 0.9).max() < 0.06


def test_volatilite_constante() -> None:
    cours = _cours(0.01 * (-1.0) ** np.arange(600)).to_frame("TSTA")
    previsions = prevoir(cours)
    assert previsions["horizon"].tolist() == list(HORIZONS)
    for colonne in ("volatilite", "volatilite_historique"):
        assert previsions[colonne].tolist() == pytest.approx([0.01 * np.sqrt(252)] * 3)


def test_agitation_recente_puis_retour_a_la_moyenne() -> None:
    calme = _simuler(600, 0.2, 0.9, graine=1)
    agite = calme.copy()
    agite[-3:] = 0.075
    previsions = prevoir(pd.DataFrame({"CALME": _cours(calme), "AGITE": _cours(agite)}))
    vol = previsions.pivot(index="horizon", columns="ticker", values="volatilite")
    assert vol.loc[5, "AGITE"] > vol.loc[20, "AGITE"] > vol.loc[60, "AGITE"]
    assert vol.loc[5, "AGITE"] > 1.3 * vol.loc[5, "CALME"]


def test_repli_sur_la_volatilite_historique() -> None:
    complet = _cours(_simuler(600, 0.1, 0.9, graine=2))
    rare = complet.where(np.arange(600) % 3 == 2)  # coté une séance sur trois : 200 cotations
    cours = pd.DataFrame(
        {
            "COMPLET": complet,
            "RARE": rare,
            "RECENT": complet.tail(100),
            "NOUVEAU": complet.tail(60),  # 59 rendements
            "FIGE": 500.0,
        }
    )
    previsions = prevoir(cours).set_index("ticker")
    methodes = previsions["methode"].groupby(level=0).first().to_dict()
    replis = dict.fromkeys(("RARE", "RECENT", "FIGE"), "historique")
    assert methodes == {"COMPLET": "garch", **replis}
    assert (previsions["volatilite"] == previsions["volatilite_historique"])[list(replis)].all()
    # Une séance sans cotation compte comme une séance sans mouvement.
    rendements = pd.Series(np.log(rare.ffill())).diff().tail(252)
    assert previsions.loc["RARE", "volatilite"].iloc[0] == pytest.approx(
        np.sqrt(252 * (rendements**2).mean())
    )
    assert previsions.loc["FIGE", "volatilite"].tolist() == [0, 0, 0]


def test_evaluation_sur_un_garch() -> None:
    jours = pd.bdate_range(end="2026-12-24", periods=2000)
    cours = pd.DataFrame(
        {f"T{g}": _cours(_simuler(2000, 0.3, 0.95, graine=g), jours) for g in range(8)}
    )
    cours.loc[jours[-200] :, "T0"] = np.nan  # radié : plus rien à constater ensuite
    rejeu = rejouer(cours, 1200)
    bilan = evaluer(rejeu)
    assert bilan.index.tolist() == list(HORIZONS)
    assert bilan.loc[60, "previsions"] < bilan.loc[5, "previsions"] < 8 * 160
    assert bilan.loc[5, "erreur_volatilite"] < bilan.loc[5, "erreur_volatilite_historique"]
    assert bilan.loc[5, "titres_mieux_prevus"] >= 7
    # L'écart est le rendement constaté, divisé par le mouvement attendu.
    ligne = rejeu[(rejeu["ticker"] == "T1") & (rejeu["horizon"] == 20)].iloc[0]
    debut, fin = cours["T1"].iloc[[ligne["position"], ligne["position"] + 20]]
    attendu = ligne["volatilite"] * np.sqrt(20 / 252)
    assert ligne["ecart"] == pytest.approx(np.log(fin / debut) / attendu)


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


def test_previsions_rangees(db: Database) -> None:
    jours = [j.to_pydatetime() for j in JOURS]
    cours = _cours(_simuler(600, 0.1, 0.9, graine=3))
    for ticker in ("TSTA", "TSTB", "TSTS", "BRVMC"):
        collection = "indices_daily" if ticker == "BRVMC" else "ohlcv_daily"
        db[collection].insert_many(
            [{"ticker": ticker, "date": j, "close": c} for j, c in zip(jours, cours, strict=True)]
        )
    suspension = [{"statut": "suspendu", "depuis": jours[-10]}]
    db["instruments"].insert_many(
        [{"ticker": "TSTA"}, {"ticker": "TSTB"}, {"ticker": "TSTS", "statuts": suspension}]
    )
    prevoir_et_stocker(db, jours[-2])
    prevoir_et_stocker(db, jours[-1])
    lignes = list(db[COLLECTION].find({"date": jours[-1]}).sort([("ticker", 1), ("horizon", 1)]))
    attendu = [(t, h) for t in ("TSTA", "TSTB") for h in HORIZONS]
    assert [(ligne["ticker"], ligne["horizon"]) for ligne in lignes] == attendu
    assert lignes[0]["methode"] == "garch" and lignes[0]["volatilite"] > 0
    assert all(ligne["prix_5"] < ligne["prix_50"] < ligne["prix_95"] for ligne in lignes)
    assert lignes[0]["prix_50"] == pytest.approx(cours.iloc[-1])

    # Les deux séances sont dans la même semaine : bornes réglées une fois, le vendredi d'avant.
    reglages = list(db[CALIBRATIONS].find())
    assert [(r["date"], r["horizon"]) for r in reglages] == [(jours[-5], h) for h in HORIZONS]
    assert all(r["bas"] < 0 < r["haut"] and 0 < r["dedans"] <= 1 for r in reglages)

    # Refait à l'identique : rien ne change. Un titre suspendu depuis perd ses prévisions.
    prevoir_et_stocker(db, jours[-1])
    assert list(db[COLLECTION].find({"_id": lignes[0]["_id"]})) == lignes[:1]
    db["instruments"].update_one({"ticker": "TSTB"}, {"$set": {"statuts": suspension}})
    prevoir_et_stocker(db, jours[-1])
    assert db[COLLECTION].distinct("ticker", {"date": jours[-1]}) == ["TSTA"]
    assert db[COLLECTION].distinct("ticker", {"date": jours[-2]}) == ["TSTA", "TSTB"]
