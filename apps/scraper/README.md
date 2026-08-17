# apps/scraper — Ingestion des données BRVM

Télécharge et parse le **Bulletin Officiel de la Cote** (BOC), la source de référence des
données de marché BRVM (voir `DECISIONS.md`). Produit des cotations validées.

**Stack** : Python 3.11 · pdfplumber · pydantic · requests

## Périmètre actuel (v0.1)

- ✅ Cotations **actions** d'une séance (OHLC, volume, valeur, variation).
- ✅ Contrôle de cohérence (variation publiée vs recalculée) — F01-04.
- ✅ Cache disque + respect du `Crawl-delay: 10` de robots.txt.
- ⏳ À venir : backfill multi-séances, obligations, indices, fiches sociétés (flottant).

## Installation

Dans le venv du projet, depuis la racine :

```bash
pip install -e "apps/scraper[dev]"
```

## Utilisation

```bash
# Ingestion d'une séance (télécharge le BOC ou lit le cache)
python -m brvm_scraper --date 2026-07-16 --out data/quotes_20260716.csv
```

En Python :

```python
from datetime import date
from brvm_scraper import ingest_actions, check_coherence

quotes = ingest_actions(date(2026, 7, 16))
anomalies = check_coherence(quotes)   # liste vide si tout est cohérent
```

## Tests

```bash
pytest apps/scraper          # 11 tests, dont un sur un BOC réel (fixture)
ruff check apps/scraper
mypy --config-file apps/scraper/pyproject.toml apps/scraper/brvm_scraper
```

## Structure

```
brvm_scraper/
  config.py       constantes (URL BOC, crawl-delay, seuils)
  models.py       StockQuote (Pydantic) — champs bruts uniquement
  boc.py          téléchargement + parsing par coordonnées
  validation.py   détection d'anomalies (cohérence)
  __main__.py     CLI d'ingestion
tests/            pytest + fixture BOC (boc_20260716.pdf)
```

_NB v1.1 : pas de Kafka (voir DECISIONS.md). Ingestion en batch quotidien (cron/Celery beat)._
