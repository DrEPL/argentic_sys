# apps/api — Backend FastAPI

API REST BRVM·AI (CDC §4.1, couche L4). Socle de **lecture** sur les données MongoDB :
actions + Safety Score, historiques, obligations, indices. Documentation interactive
auto-générée (Swagger) sur `/docs`.

**Stack** : Python 3.11 · FastAPI · Pydantic · pymongo
**À venir** (phases ultérieures, CDC §3.3/§2.5) : auth JWT/OAuth2, WebSocket temps réel,
rate limiting, plans SaaS.

## Endpoints (v0.2)

| Méthode | Route | Description |
|---|---|---|
| GET | `/health` | État + volumétrie des collections |
| GET | `/data-status` | État de chaque jeu de données : date, dernière mise à jour, couverture, éléments manquants |
| GET | `/stocks?date=&secteur=` | Actions + Safety Score, sa fiabilité, note des comptes et statut de cotation, classées (« lecture incomplète » après les autres), titres radiés exclus ; filtres date (état au JJ) et secteur |
| GET | `/stocks/{ticker}?days=N` | Fiche : score et sa fiabilité, métriques de risque et de liquidité, note des comptes et ses critères (`comptes`), historique récent, suspensions et reprises, opérations sur titre, notations |
| GET | `/stocks/{ticker}/history?days=N` | Historique OHLCV, avec la clôture en dollars (`close_usd`) |
| GET | `/stocks/{ticker}/scores` | Courbe de sûreté (score et fiabilité, séance par séance) |
| GET | `/stocks/{ticker}/indicators?days=N` | Indicateurs techniques, séance par séance (RSI, MACD, Bollinger, moyennes mobiles, etc.) |
| GET | `/stocks/{ticker}/predictions?date=` | Volatilité prévue et fourchettes de prix à 5, 20 et 60 séances, avec la justesse constatée des fourchettes |
| GET | `/stocks/{ticker}/fundamentals` | Comptes annuels, bénéfice par action et PER, du dernier exercice au plus ancien |
| GET | `/dividends?ticker=&debut=&fin=&limit=N` | Dividendes : brut, net, rendement, dates, avis officiel ; période sur la date de paiement |
| GET | `/notices?ticker=&famille=&debut=&fin=&limit=N` | Avis officiels et lien vers leur PDF ; familles dividende, assemblee, comptes, notation, capital, cotation, marche, societe, autre |
| GET | `/bonds?date=&type=` | Obligations d'une séance, de la plus sûre à la moins sûre : note de risque, échéance, cours, rendement, duration ; filtres date et type (souveraine, institution, entreprise, fctc, sukuk, convertible) |
| GET | `/bonds/{code}` | Détail d'une obligation : sa note de risque et ce qui l'explique, ses notes d'agence ou celles de son émetteur |
| GET | `/indices` | Indices BRVM + dernier niveau |
| GET | `/indices/{code}/history?days=N` | Historique d'un indice |
| GET | `/market` | Résumé marché : indices de la séance, cours du dollar, plus fortes hausses/baisses |

Les endpoints « instantanés » acceptent `?date=AAAA-MM-JJ` et renvoient l'état de la séance
la plus récente à cette date (les données sont stockées par jour). Sans `date` : le plus récent.

Chaque réponse porte la date de ses données (`date`, `date_score`, `date_cours`). Un titre inconnu
donne une erreur 404, un titre connu sans donnée une liste vide (404 pour les prévisions).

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
