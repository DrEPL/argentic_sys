# apps/agents — Agents d'analyse et batch du soir

Le **batch du soir** (taskiq, sans LLM) enchaîne la collecte du BOC, les indicateurs techniques, le
score de fiabilité des données et le **Safety Score**.
(À venir, CDC v1.2 §4.3 : Prédicteur et Sentiment dans le batch, puis le Conseiller sous LangGraph.)

## Batch du soir (CDC §4.3.1)

| Étape | Module | Collections écrites |
|---|---|---|
| Collecte | `brvm_scraper.collecte` | `market_data`, `bonds`, `ohlcv_daily`, `indices_daily`, `data_quality`, `instruments` (statut de cotation), `dividends` |
| Indicateurs | `indicateurs.py` | `indicators` |
| Fiabilité | `fiabilite.py` | `data_quality` |
| Safety Score | `safety.py` | `risk_scores` |
| Avis et dividendes | `brvm_scraper.avis` | `corporate_events`, `dividends` |
| Notations | `brvm_scraper.notations` | `notations` |
| Fondamentaux | `brvm_scraper.fondamentaux` | `fundamentals`, `instruments` (nombre de titres, flottant) |
| Cours du dollar | `brvm_scraper.taux_change` | `exchange_rates` |
| État des données | `etat.py` | `data_status` |

Il passe cinq fois par jour (7 h, 13 h, 17 h, 19 h et 21 h, heure d'Abidjan), week-end compris, car
la BRVM publie souvent le BOC en retard. Chaque passage traite tous les bulletins manquants des 10
derniers jours ouvrés. Le statut de chaque séance est dans `batch_runs`. Les avis, les notations, les
fondamentaux et le cours du dollar sont mis à jour en dernier, même sans nouveau bulletin : s'ils
échouent, les scores sont déjà publiés.

**Avant le premier lancement**, l'historique doit avoir moins de 10 jours ouvrés de retard, sinon
le batch refuse de tourner. Le backfill remplace les séries de l'ancien dépôt (voir DECISIONS.md) :

```bash
python -m brvm_scraper.avis
python -m brvm_scraper.backfill
python -m brvm_scraper.indices
python -m brvm_scraper.fondamentaux
```

```bash
# Avec Docker : worker + planificateur
docker compose --profile batch up -d --build

# Un passage tout de suite, sans worker, jusqu'à la séance indiquée
python -m brvm_agents.batch --date 2026-12-24

# Sans Docker, dans deux terminaux
taskiq worker brvm_agents.batch:broker --workers 1
taskiq scheduler brvm_agents.batch:scheduler

# Recalculer les indicateurs sur tout l'historique (après un backfill), sans ceux des barres écartées
python -m brvm_agents.indicateurs
```

### Alertes par email (CDC F04-07)

Le batch écrit à l'équipe quand le site de la BRVM est en panne, quand un bulletin est refusé ou
introuvable depuis 5 jours (hors jours fériés connus), quand une étape échoue, quand un titre est suspendu, repris, radié ou
admis, quand ses données deviennent peu fiables, que sa série est rompue ou que son cours saute sans
avis connu, quand un dividende annoncé dans le bulletin n'a pas pu être rangé, quand un avis de
notation doit être lu à la main, quand la capitalisation du bulletin ne correspond plus aux nombres
de titres en base, et quand un jeu de données prend du retard ou devient incomplet. Un seul email par
passage regroupe les alertes. Elles sont gardées dans `alertes_internes` : un email qui ne part pas
est renvoyé au passage suivant.

Renseigner `SMTP_USER` et `SMTP_PASSWORD` dans `.env` (voir `.env.example`), puis :

```bash
docker compose --profile batch up -d                                   # relit le .env
docker compose --profile batch exec batch-worker python -m brvm_agents.alertes   # email de test
```

## État des données (CDC F01-12)

À la fin de chaque passage, le batch relève pour 12 jeux de données la date la plus récente, la
dernière mise à jour et la couverture, avec la liste de ce qui manque. L'équipe reçoit une alerte
quand un jeu prend du retard ou devient incomplet. L'API les donne sur `/data-status`. Pour les
contrôler et les afficher tout de suite :

```bash
python -m brvm_agents.etat
```

Les limites de chaque jeu sont dans `JEUX`, en tête du module.

## Safety Score (CDC §2.2.3)

Note sur 100 par titre (100 = plus sûr), depuis l'historique OHLCV (`ohlcv_daily`) et
l'indice de marché (`indices_daily`). Six métriques transverses :

| Métrique | Poids | Plus sûr = |
|---|---|---|
| Volatilité annualisée | 20 | plus basse |
| Ratio de Sharpe | 20 | plus haut |
| VaR 95 % historique | 15 | plus basse |
| Max drawdown (252 j) | 15 | plus bas |
| Liquidité (valeur échangée) | 15 | plus haute |
| Beta (vs BRVM Composite) | 10 | plus bas |

Chaque métrique → sous-score 0-100 (rang transverse), pondéré → Safety Score. Stocké dans
la collection `risk_scores`.

**Approximations v0** (voir DECISIONS.md) : liquidité en proxy (valeur échangée ; le
flottant, désormais complet, n'est pas encore pris en compte), beta vs Composite, sentiment différé.

## Installation & usage

```bash
pip install -e "apps/scraper[dev]" -e "apps/agents[dev]"     # depuis la racine, dans le venv
python -m brvm_agents.safety          # calcule, classe et stocke le Safety Score
```

## Tests

```bash
pytest apps/agents
uvx ruff check apps/agents
uvx ruff format --check apps/agents
uvx ty check apps/agents   # venv activé, pour trouver les dépendances
```

## Structure

```
brvm_agents/
  config.py     connexion MongoDB, taux sans risque
  batch.py      tâches taskiq, planification et publication
  alertes.py    alertes internes par email
  indicateurs.py  RSI, MACD, Bollinger, stochastique, EMA, Z-score, ADX, ATR, OBV
  fiabilite.py  score de fiabilité des données (F01-09)
  etat.py       date et couverture de chaque jeu de données (F01-12)
  safety.py     métriques de risque + Safety Score + stockage + CLI
tests/          pytest (orientation du score sur données synthétiques)
```
