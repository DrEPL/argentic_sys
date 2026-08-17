# apps/scraper — Ingestion des données BRVM

Télécharge et parse le **Bulletin Officiel de la Cote** (BOC), la source de référence des
données de marché BRVM (voir `DECISIONS.md`). Produit des cotations validées, puis les range
dans MongoDB (cotations) et MinIO (PDF bruts).

**Stack** : Python 3.11 · pdfplumber · pydantic · pymongo · minio

## Périmètre actuel (v0.1)

- ✅ Cotations **actions** d'une séance (OHLC, volume, valeur, variation).
- ✅ Contrôle de cohérence (variation publiée vs recalculée) — F01-04.
- ✅ Cache disque + respect du `Crawl-delay: 10` de robots.txt.
- ✅ Rangement dans **MongoDB** (collection `market_data`, upsert idempotent) et **MinIO** (PDF bruts).
- ✅ Backfill historique OHLCV 1998→présent (dépôt public) dans `ohlcv_daily` — ~157 k barres, 47 titres.
- ⏳ À venir : obligations, indices, fiches sociétés (flottant).

## Installation

Dans le venv du projet, depuis la racine :

```bash
pip install -e "apps/scraper[dev]"
```

## Utilisation

```bash
# Ingestion d'une séance (télécharge le BOC ou lit le cache)
python -m brvm_scraper --date 2026-07-16 --out data/quotes_20260716.csv

# ... et ranger dans MongoDB + MinIO (nécessite : docker compose up -d)
python -m brvm_scraper --date 2026-07-16 --store

# lien HTTP temporaire (1 h) vers le PDF brut — à générer à la demande, jamais stocké
python -m brvm_scraper --date 2026-07-16 --link

# Backfill de tout l'historique OHLCV (1998->présent) dans la collection ohlcv_daily
python -m brvm_scraper.backfill                 # les 47 titres
python -m brvm_scraper.backfill --limit 3       # test rapide (3 titres)
```

En Python :

```python
from datetime import date
from brvm_scraper import ingest_actions, check_coherence, MongoStore, ObjectStore

quotes = ingest_actions(date(2026, 7, 16))
anomalies = check_coherence(quotes)          # liste vide si tout est cohérent
MongoStore().save_quotes(quotes)             # upsert (ticker, date)
```

## Tests

```bash
pytest apps/scraper          # 13 tests (BOC réel + intégration Mongo/MinIO si dispo)
ruff check apps/scraper
mypy --config-file apps/scraper/pyproject.toml apps/scraper/brvm_scraper
```

Les tests d'intégration (`test_storage.py`) sont **ignorés automatiquement** si MongoDB/MinIO
ne tournent pas.

## Structure

```
brvm_scraper/
  config.py       constantes (URL BOC, crawl-delay, connexions Mongo/MinIO)
  models.py       StockQuote (bulletin BOC) + DailyBar (OHLCV historique)
  boc.py          téléchargement + parsing par coordonnées
  validation.py   détection d'anomalies (cohérence)
  storage.py      MongoStore (cotations + barres) + ObjectStore (fichiers -> MinIO)
  backfill.py     backfill GitHub 1998->présent -> ohlcv_daily (+ CSV bruts MinIO)
  __main__.py     CLI d'ingestion (--store / --link)
tests/            pytest + fixture BOC (boc_20260716.pdf)

Deux collections MongoDB : `market_data` (bulletin BOC quotidien) et `ohlcv_daily`
(série OHLCV historique). Voir DECISIONS.md.
```

_NB v1.1 : pas de Kafka (voir DECISIONS.md). Ingestion en batch quotidien (cron/Celery beat)._
