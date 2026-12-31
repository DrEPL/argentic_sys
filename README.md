# BRVM·AI

Plateforme SaaS multi-agents d'analyse et de conseil financier sur la **Bourse Régionale
des Valeurs Mobilières** (BRVM, 8 pays UEMOA, 48 sociétés cotées).

## État

Le scraper, le Safety Score (v1), la note des comptes, la prévision de volatilité et ses fourchettes
de prix, la note de risque des obligations, l'API de lecture, une première version du batch du soir,
ses alertes par email, le statut de cotation, les avis officiels, les dividendes, les fondamentaux, les
cours en dollars, l'ajustement des fractionnements, le rejet des cours douteux, le rendement des
obligations, les notes des agences et l'intégration continue existent. Le Sentiment, le Conseiller, le
dashboard et les notifications restent à construire. Les deux spikes sont terminés : seuls leurs
rapports sont conservés.

- **Cahier des charges** : [`CAHIER_DES_CHARGES.md`](CAHIER_DES_CHARGES.md), v1.2 (agents en deux couches, taskiq, LangGraph, OpenFGA)
- **Décisions structurantes** : [`DECISIONS.md`](DECISIONS.md)
- **Spike données** : [`RAPPORT_SPIKE.md`](docs/spikes/RAPPORT_SPIKE.md) : BOC validé (1033/1033)
- **Spike prédictions** : [`RAPPORT_SPIKE_ML.md`](docs/spikes/RAPPORT_SPIKE_ML.md) : pas de gain face à la marche aléatoire

## Structure (monorepo)

```
apps/
  api/            Backend FastAPI (REST + WebSocket)
  agents/         Batch d'agents (taskiq) + Conseiller (LangGraph)
  ml/             Pipelines ML (la prévision de volatilité est dans agents/)
  scraper/        Ingestion BOC (pdfplumber), backfill, fiches, RSS
  web/            Frontend Next.js 14
  notifications/  Alertes multi-canal (taskiq + Twilio)
infra/            Terraform · Kubernetes · Helm · Docker
shared/schemas/   Schémas Pydantic / Zod partagés
tests/            Intégration (testcontainers) + E2E (Playwright)
docs/             Documentation MkDocs
docs/spikes/      Rapports des deux spikes (données, prédictions)
```

## Architecture (rappel v1.2)

Batch du soir (planificateur taskiq) → parsing BOC → base (MongoDB/PostgreSQL) →
cache Redis (pub/sub) pour le temps réel léger. **Pas de message broker** en v1
(débit réel ~1 évén./s, cf. DECISIONS.md).
