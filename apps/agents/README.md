# apps/agents — Agents d'analyse (Risk Manager)

Agents d'analyse BRVM. Premier agent livré : le **Risk Manager** — le Safety Score.
(À venir, CDC v1.2 §4.3 : Collecteur, Prédicteur et Sentiment dans le batch du soir taskiq,
puis le Conseiller sous LangGraph.)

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

**Approximations v0** (voir DECISIONS.md) : liquidité en proxy (valeur échangée, faute de
flottant complet — 31/47), beta vs Composite, sentiment différé.

## Installation & usage

```bash
pip install -e "apps/agents[dev]"     # depuis la racine, dans le venv
python -m brvm_agents.safety          # calcule, classe et stocke le Safety Score
```

## Tests

```bash
pytest apps/agents
ruff check apps/agents/brvm_agents
mypy --config-file apps/agents/pyproject.toml apps/agents/brvm_agents
```

## Structure

```
brvm_agents/
  config.py     connexion MongoDB, taux sans risque
  safety.py     métriques de risque + Safety Score + stockage + CLI
tests/          pytest (orientation du score sur données synthétiques)
```
