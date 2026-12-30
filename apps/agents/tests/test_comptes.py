"""Tests de la note des comptes sur des sociétés fictives (sans base)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd
import pytest

from brvm_agents.comptes import (
    FINANCE,
    HORS_FINANCE,
    POIDS,
    comparer,
    dernier_dividende,
    mesurer_comptes,
    noter,
)

FICHE = {
    "ca": 1500,
    "resultat_net": 200,
    "capitaux_propres": 1000,
    "total_bilan": 4000,
    "ratio_de_solvabilite": 14.0,
}
ANCIENNE = {"ca": 1000, "resultat_net": 100}


def _dividende(exercice: int, annonce: str, **champs: Any) -> dict[str, Any]:
    return {
        "exercice": exercice,
        "date_annonce": datetime.fromisoformat(annonce),
        "devise": "FCFA",
        "net": 90.0,
        "facteur_ajustement": 1.0,
        **champs,
    }


def test_mesures_d_une_societe() -> None:
    mesures = mesurer_comptes(FICHE, ANCIENNE, finance=False)
    assert mesures == {
        "rentabilite": 20,
        "croissance_ca": 1.5,
        "croissance_benefice": 2,
        "solidite": 25,
    }
    assert mesurer_comptes(FICHE, ANCIENNE, finance=True)["solidite"] == 14


@pytest.mark.parametrize(
    ("champs", "base", "critere", "attendu"),
    [
        ({"resultat_net": -50}, 100, "croissance_benefice", -0.5),
        ({"resultat_net": -50}, -100, "croissance_benefice", 0),  # toujours en perte
        ({"resultat_net": 50}, -100, "croissance_benefice", None),  # retour aux bénéfices
        ({"capitaux_propres": -10}, 100, "rentabilite", None),
        ({"capitaux_propres": -10, "resultat_net": -50}, 100, "rentabilite", 0),
        ({"capitaux_propres": None}, 100, "solidite", None),
        ({"total_bilan": 4}, 100, "solidite", None),  # bilan en milliards au lieu de millions
    ],
)
def test_pertes_et_donnees_absentes(
    champs: dict[str, Any], base: float, critere: str, attendu: float | None
) -> None:
    ancienne = ANCIENNE | {"resultat_net": base}
    mesure = mesurer_comptes(FICHE | champs, ancienne, finance=False)[critere]
    assert np.isnan(mesure) if attendu is None else mesure == attendu


def test_dernier_dividende() -> None:
    ancien, nouveau = _dividende(2024, "2025-07-01"), _dividende(2025, "2026-07-01", net=100.0)
    juin, juillet, octobre = datetime(2026, 6, 30), datetime(2026, 7, 1), datetime(2026, 10, 1)
    assert dernier_dividende([ancien, nouveau], juin) == 90  # le nouveau n'est pas annoncé
    assert dernier_dividende([ancien, nouveau], juillet) == 100
    assert dernier_dividende([ancien], juillet) == 90
    assert dernier_dividende([ancien], octobre) is None  # la société n'a rien versé cette année
    # Fractionnement de 10 pour 1 depuis le paiement.
    assert dernier_dividende([nouveau | {"facteur_ajustement": 0.1}], octobre) == pytest.approx(10)


@pytest.mark.parametrize("champs", [{"net": None}, {"devise": "USD_CENT"}])
def test_dividende_au_montant_inconnu(champs: dict[str, Any]) -> None:
    dividende = dernier_dividende([_dividende(2025, "2026-07-01", **champs)], datetime(2026, 12, 1))
    assert dividende is not None and np.isnan(dividende)


def test_points_par_rapport_a_la_mediane() -> None:
    valeurs = pd.Series({"A": 10.0, "B": 20.0, "C": 5.0, "D": -3.0, "E": 30.0, "F": np.nan})
    secteurs = pd.Series("ENERGIE", index=valeurs.index)
    tableau = comparer(valeurs, secteurs)
    assert set(tableau["mediane"]) == {10} and set(tableau["groupe"]) == {"ENERGIE"}
    assert tableau["points"].tolist()[:5] == [50, 100, 25, 0, 100]
    assert np.isnan(tableau.loc["F", "points"])


def test_groupe_elargi() -> None:
    # Quatre sociétés dans l'énergie, cinq dans l'industrie dont trois sans dividende, une banque.
    valeurs = pd.Series([2, 4, 6, 8, 0, 0, 0, 5, 7, 99], index=list("ABCDEFGHIJ"), dtype=float)
    secteurs = pd.Series(["ENERGIE"] * 4 + ["INDUSTRIELS"] * 5 + [FINANCE], index=valeurs.index)
    tableau = comparer(valeurs, secteurs)
    assert set(tableau["groupe"][:9]) == {HORS_FINANCE}
    assert set(tableau["mediane"][:9]) == {4}
    # Une société financière ne se compare jamais aux autres, même seule dans son groupe.
    assert tableau.loc["J"].to_dict() == {"mediane": 99, "groupe": FINANCE, "points": 50}


def test_note_et_criteres_manquants() -> None:
    mesures = pd.DataFrame(10.0, index=list("ABCDE"), columns=list(POIDS))
    mesures.loc["A", "rentabilite"] = 20  # 100 points, 50 ailleurs
    mesures.loc["B", ["rentabilite", "solidite"]] = np.nan  # 60 % des poids : noté
    mesures.loc["C", ["rentabilite", "solidite", "croissance_ca"]] = np.nan  # 52 % : pas de note
    mesures.loc["D", "prix"] = -1  # en perte
    notes = noter(mesures, pd.Series("ENERGIE", index=mesures.index))
    assert notes["couverture"].tolist() == [100, 60, 52, 100, 100]
    assert notes["note_comptes"].tolist()[:2] == [60, 50] and pd.isna(notes["note_comptes"]["C"])
    assert notes["note_comptes"]["D"] == 40
    # Le prix payé est rendu en PER, qui n'existe pas pour une société en perte.
    prix = {t: notes["criteres"][t]["prix"] for t in "AD"}
    assert (prix["A"]["valeur"], prix["A"]["mediane"]) == (10, 10)
    assert (prix["D"]["valeur"], prix["D"]["points"]) == (None, 0)
