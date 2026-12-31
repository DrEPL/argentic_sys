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
- ✅ Backfill historique OHLCV 2006→présent (dépôt public `harzat/brvm-data-public`) dans `ohlcv_daily` : 48 titres, inversion bas/ouverture corrigée.
- ✅ **Opérations sur titre** : cours et volumes ajustés des fractionnements, attributions gratuites, droits de souscription et dividendes exceptionnels, d'après les avis officiels (F01-07).
- ✅ **Barres douteuses écartées** : jours fériés, cours hors fourchette et pointes isolées sont retirés des séries et gardés dans `lignes_ecartees` avec leur motif (F01-04).
- ✅ Référentiel `instruments` (ticker → nom) enrichi du capital et du **flottant** daté via les fiches sociétés BRVM (45 fiches, souvent anciennes), et du **secteur** officiel, lu chaque soir dans le BOC.
- ✅ **Fondamentaux** dans `fundamentals` : comptes de 5 exercices, bénéfice par action, PER, plus le nombre de titres et le flottant de toute la cote dans `instruments`, contrôlés avec le BOC (F01-10).
- ✅ Backfill des bulletins BOC (2018→présent) dans `market_data`.
- ✅ Backfill des **indices** BRVM (Composite, BRVM-30, sectoriels) dans `indices_daily` : 18 indices, environ 50 000 points. Chaque soir, la collecte ajoute les 11 indices du bulletin : Composite, BRVM-30, Prestige, Principal et les 7 secteurs.
- ✅ **Obligations** (BOC) dans `bonds` : environ 215 par séance, avec le capital restant dû, les cours, les coupons, la date d'échéance, le rendement et la duration (F01-05).
- ✅ **Statut de cotation** dans `instruments` : suspensions, reprises, radiations et admissions, lues chaque soir dans le BOC (mention « SP ») et complétées par les avis officiels (F01-11).
- ✅ **Avis officiels** dans `corporate_events` : environ 7 500 avis depuis 1998, classés en neuf familles, avec le lien vers chaque PDF (F01-03). L'archivage des PDF attend le serveur.
- ✅ **Dividendes** dans `dividends` : brut, net, détachement et paiement par titre et par exercice, comparés au BOC (F01-03).
- ✅ **Notations** des États, des sociétés et des fonds de titrisation dans `notations`, chacune avec sa date et sa source (F01-05).
- ✅ **Cours du dollar** en FCFA dans `exchange_rates`, chaque jour depuis 1999, même calcul que la BCEAO (CDC §2.2.1).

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

# Backfill de l'historique OHLCV (2006->présent) dans ohlcv_daily.
# Sur la période couverte, remplace les barres issues de l'ancien dépôt, mais garde celles du BOC.
# À lancer après brvm_scraper.avis : les ajustements et les jours fériés viennent des avis officiels.
python -m brvm_scraper.backfill                 # toute la cote (48 titres)
python -m brvm_scraper.backfill --limit 3       # test rapide (3 titres)

# Référentiel des sociétés (ticker -> nom) depuis market_data
python -m brvm_scraper.instruments

# Backfill des bulletins BOC riches (2018->présent) dans market_data — ~5-6h en complet
python -m brvm_scraper.boc_backfill --from 2026-06-22 --to 2026-07-21

# Enrichir instruments avec le flottant et le capital depuis les fiches sociétés BRVM (~10 min)
python -m brvm_scraper.fiches

# Comptes annuels, PER, nombre de titres et flottant (relançable, après fiches)
python -m brvm_scraper.fondamentaux

# Backfill des indices BRVM (Composite, BRVM-30, sectoriels) dans indices_daily, après les avis
python -m brvm_scraper.indices

# Historique des suspensions, reprises et admissions depuis les avis BRVM (relançable)
python -m brvm_scraper.statuts

# Avis officiels et dividendes (relançable)
python -m brvm_scraper.avis

# ... et archiver 500 PDF dans MinIO (environ 1 h 45). À garder pour le serveur : 7 Go en tout
python -m brvm_scraper.avis --pdf 500

# Obligations d'une séance (BOC) dans la collection bonds
python -m brvm_scraper.bonds --date 2026-07-16

# Cours du dollar : toute la série la première fois, puis les nouveaux jours
python -m brvm_scraper.taux_change
```

Deux fichiers de `brvm_scraper/` se complètent à la main :
- `notations.csv` : ajouter une ligne à chaque nouvelle note, surtout celles des États. Le batch la range
  au passage suivant, une fois les conteneurs reconstruits. `emetteur` est le nom de l'émetteur, ou le
  code de l'obligation quand la note est la sienne (`FSNLC.O1`).
- `echeances.csv` : dates d'échéance et remboursements que le bulletin ne permet pas de fixer. Pour un
  nouvel emprunt, lire sa [fiche technique au DC/BR](https://dcbruemoa.org/fiche-technique). `tranches`
  est le nombre de remboursements égaux (`8`), ou les parts de capital successives (`5+5+30+30`). Vide,
  la règle par défaut s'applique : deux ans de différé, puis une tranche égale à chaque coupon.
  L'origine est `fiche` (DC/BR), `titre` (année lue dans un ancien bulletin), `paliers` (baisses du
  nominal), `premiere_cotation` (date d'émission déduite du premier coupon) ou `avis` (document officiel
  ou presse).

En Python :

```python
from datetime import date
from brvm_scraper import ingest_actions, check_coherence, MongoStore, ObjectStore

quotes = ingest_actions(date(2026, 7, 16))
anomalies = check_coherence(quotes)  # liste vide si tout est cohérent
MongoStore().save_quotes(quotes)  # upsert (ticker, date)
```

## Tests

```bash
pytest apps/scraper          # BOC réel + intégration Mongo/MinIO si dispo
uvx ruff check apps/scraper
uvx ruff format --check apps/scraper
uvx ty check apps/scraper   # venv activé, pour trouver les dépendances
```

Les tests d'intégration (`test_storage.py`) sont **ignorés automatiquement** si MongoDB/MinIO
ne tournent pas.

## Structure

```
brvm_scraper/
  config.py       constantes (URL BOC, crawl-delay, connexions Mongo/MinIO)
  horodatage.py   created_at et updated_at des lignes qui peuvent changer
  models.py       StockQuote + Bond (bulletin BOC) + DailyBar (OHLCV historique)
  boc.py          téléchargement + parsing par coordonnées
  validation.py   cohérence des cotations, rejet des barres douteuses -> lignes_ecartees (F01-04)
  calendrier.py   jours fériés et fermetures de la BRVM
  storage.py      MongoStore (cotations + barres) + ObjectStore (fichiers -> MinIO)
  backfill.py     backfill GitHub 2006->présent -> ohlcv_daily (+ CSV bruts MinIO)
  boc_backfill.py backfill des bulletins BOC (2018->présent) -> market_data
  instruments.py  référentiel ticker -> nom (collection instruments)
  fiches.py       enrichit instruments (flottant daté, capital) via les fiches BRVM
  fondamentaux.py comptes et PER -> fundamentals ; nombre de titres et flottant -> instruments
  indices.py      backfill des indices BRVM -> indices_daily (marché de référence pour le beta)
  collecte.py     collecte du soir : BOC -> toutes les collections, rattrapage, journal qualité
  statuts.py      statut de cotation (F01-11) -> liste statuts d'instruments
  avis.py         avis officiels (F01-03) -> corporate_events ; PDF -> MinIO à la demande
  registre.py     lecture des registres JSON du dépôt public
  operations.py   fractionnements, attributions et droits (F01-07) : lecture et ajustement
  dividendes.py   dividendes du dépôt public et du BOC -> dividends
  bonds.py        ingestion des obligations (BOC) -> collection bonds
  rendement.py    échéancier, rendement et duration des obligations
  echeances.csv   échéances et remboursements que le bulletin ne permet pas de fixer
  notations.py    notes des émetteurs -> notations, lecture des fiches Bloomfield
  notations.csv   notes tenues à la main, avec leur source
  taux_change.py  cours du dollar en FCFA -> exchange_rates
  __main__.py     CLI d'ingestion (--store / --link)
tests/            pytest + fixture BOC (boc_20260716.pdf)
```

Collections MongoDB : `market_data` (bulletin BOC, riche, 2018->présent), `ohlcv_daily`
(série OHLCV historique), `instruments` (référentiel ticker -> nom, nombre de titres, flottant,
statuts, opérations sur titre), `corporate_events` (avis officiels), `dividends` et `fundamentals` (une fiche par titre et
par exercice), `lignes_ecartees` (barres retirées des séries, avec leur motif), `bonds` (une
fiche par obligation et par séance), `notations` (une fiche par note),
`exchange_rates` (un cours du dollar par jour).

Onze collections, dont les lignes peuvent être corrigées ou recalculées après coup, portent
`created_at` et `updated_at` (en UTC) : `ohlcv_daily`, `indices_daily`, `bonds`, `instruments`,
`dividends`, `fundamentals`, `data_quality`, `risk_scores`, `predictions`, `calibrations` et
`bond_scores`. `updated_at` ne bouge que si une valeur change. Sur une base plus ancienne, lancer une
fois :

```bash
python -m brvm_scraper.horodatage
```

Voir DECISIONS.md.

_NB v1.1 : pas de Kafka (voir DECISIONS.md). Ingestion en batch quotidien (planificateur taskiq, voir `apps/agents`)._
