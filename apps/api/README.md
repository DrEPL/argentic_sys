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
| GET | `/data-status` | État de chaque jeu de données : date, dernière mise à jour, couverture, éléments manquants |
| GET | `/stocks?date=&secteur=` | Actions + Safety Score, sa fiabilité, note des comptes et statut de cotation, classées (« lecture incomplète » après les autres), titres radiés exclus ; filtres date (état au JJ) et secteur |
| GET | `/stocks/{ticker}?days=N` | Fiche : score et sa fiabilité, métriques de risque et de liquidité, note des comptes et ses critères (`comptes`), historique récent, suspensions et reprises, opérations sur titre, notations |
| GET | `/stocks/{ticker}/history?days=N` | Historique OHLCV, avec la clôture en dollars (`close_usd`) |
| GET | `/stocks/{ticker}/scores` | Courbe de sûreté (score et fiabilité, séance par séance) |
| GET | `/bonds?date=&type=` | Obligations d'une séance : échéance, cours, rendement, duration ; filtres date et type (souveraine, institution, entreprise, fctc, sukuk, convertible) |
| GET | `/bonds/{code}` | Détail d'une obligation, avec ses notes d'agence ou celles de son émetteur |
| GET | `/indices` | Indices BRVM + dernier niveau |
| GET | `/indices/{code}/history?days=N` | Historique d'un indice |
| GET | `/market` | Résumé marché : indices de la séance, cours du dollar, plus fortes hausses/baisses |

Les endpoints « instantanés » acceptent `?date=AAAA-MM-JJ` et renvoient l'état de la séance
la plus récente à cette date (les données sont stockées par jour). Sans `date` : le plus récent.

## Installation & lancement

```bash
pip install -e "apps/api[dev]"                       # depuis la racine, dans le venv
uvicorn brvm_api.main:app --port 8000 --reload        # démarre l'API
```

Puis : http://localhost:8000/docs (Swagger).

## Tests

```bash
pytest apps/api          # TestClient sur une base temporaire (docker compose up -d mongodb)
uvx ruff check apps/api
uvx ruff format --check apps/api
uvx ty check apps/api   # venv activé, pour trouver les dépendances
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
