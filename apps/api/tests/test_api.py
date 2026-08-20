"""Tests de l'API (TestClient in-process). Nécessitent MongoDB peuplé (docker compose up)."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from brvm_api.db import get_db
from brvm_api.main import app


def _mongo_up() -> bool:
    try:
        get_db().command("ping")
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _mongo_up(), reason="MongoDB non disponible")
client = TestClient(app)


def test_health() -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_list_stocks_classes_par_score() -> None:
    resp = client.get("/stocks")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) >= 40  # ~47 actions
    scored = [s for s in data if s["safety_score"] is not None]
    assert scored[0]["safety_score"] >= scored[-1]["safety_score"]  # trié décroissant


def test_stock_detail() -> None:
    resp = client.get("/stocks/SNTS")
    assert resp.status_code == 200
    detail = resp.json()
    assert detail["ticker"] == "SNTS"
    assert len(detail["history"]) > 0


def test_stock_inconnu_404() -> None:
    assert client.get("/stocks/ZZZZ").status_code == 404


def test_bonds() -> None:
    resp = client.get("/bonds")
    assert resp.status_code == 200
    assert len(resp.json()) > 100


def test_indices() -> None:
    resp = client.get("/indices")
    assert resp.status_code == 200
    assert "BRVMC" in {i["code"] for i in resp.json()}


def test_stock_scores() -> None:
    resp = client.get("/stocks/SNTS/scores")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) >= 1
    assert "safety_score" in body[0] and "date" in body[0]


def test_bond_detail() -> None:
    codes = [b["code"] for b in client.get("/bonds").json()]
    assert codes
    resp = client.get(f"/bonds/{codes[0]}")
    assert resp.status_code == 200
    assert resp.json()["code"] == codes[0]


def test_bonds_filtre_type() -> None:
    resp = client.get("/bonds", params={"type": "souveraine"})
    assert resp.status_code == 200
    assert all(b["type"] == "souveraine" for b in resp.json())


def test_index_history() -> None:
    resp = client.get("/indices/BRVMC/history", params={"days": 30})
    assert resp.status_code == 200
    assert len(resp.json()) > 0


def test_market() -> None:
    resp = client.get("/market")
    assert resp.status_code == 200
    data = resp.json()
    assert data["indices"] and "hausses" in data and "baisses" in data
