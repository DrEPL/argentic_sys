# apps/api — Backend FastAPI

API REST BRVM·AI (CDC §4.1, couche L4). Socle de **lecture** sur les données MongoDB :
actions + Safety Score, historiques, obligations, indices. Documentation interactive
auto-générée (Swagger) sur `/docs`.

**Stack** : Python 3.11 · FastAPI · Pydantic · pymongo
**À venir** (phases ultérieures, CDC §3.3/§2.5) : auth JWT/OAuth2, WebSocket temps réel,
rate limiting, plans SaaS.

## Endpoints (v0)

| Méthode | Route | Description |
|---|---|---|
| GET | `/health` | État + volumétrie des collections |
| GET | `/stocks` | Actions + Safety Score, classées (plus sûr → plus risqué) |
| GET | `/stocks/{ticker}` | Fiche : score, métriques de risque, historique récent |
| GET | `/stocks/{ticker}/history?days=N` | Historique OHLCV |
| GET | `/bonds` | Obligations de la dernière séance |
| GET | `/indices` | Indices BRVM + dernier niveau |

## Installation & lancement

```bash
pip install -e "apps/api[dev]"                       # depuis la racine, dans le venv
uvicorn brvm_api.main:app --port 8000 --reload        # démarre l'API
```

Puis : http://localhost:8000/docs (Swagger).

## Tests

```bash
pytest apps/api          # TestClient (nécessite MongoDB peuplé : docker compose up -d)
ruff check apps/api/brvm_api
mypy --config-file apps/api/pyproject.toml apps/api/brvm_api
```

## Structure

```
brvm_api/
  config.py   connexion MongoDB
  db.py       client mutualisé + dépendance FastAPI
  models.py   schémas de réponse (Pydantic)
  main.py     application FastAPI + routes
tests/        pytest (TestClient in-process)
```
