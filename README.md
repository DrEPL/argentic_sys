# BRVM·AI

Plateforme SaaS multi-agents d'analyse et de conseil financier sur la **Bourse Régionale
des Valeurs Mobilières** (BRVM — 8 pays UEMOA, 47 sociétés cotées).

## État

Phase d'amorçage. Le risque données a été levé (spike `spike-data/`). Le spike prédictions
(`spike-ml/`) valide la faisabilité ML avant d'écrire la Phase 2.

- **Cahier des charges** : [`CAHIER_DES_CHARGES.md`](CAHIER_DES_CHARGES.md) — v1.1 (Kafka retiré, 3 sources de données)
- **Plan commercial** : [`PLAN_COMMERCIAL.md`](PLAN_COMMERCIAL.md)
- **Décisions structurantes** : [`DECISIONS.md`](DECISIONS.md)
- **Spike données** : [`spike-data/`](spike-data/) — extracteur BOC validé (1033/1033)
- **Spike prédictions** : [`spike-ml/`](spike-ml/) — notebook Colab/Kaggle

## Structure (monorepo)

```
apps/
  api/            Backend FastAPI (REST + WebSocket)
  agents/         5 agents CrewAI + orchestration
  ml/             Modèles prédictifs, pipelines ML
  scraper/        Ingestion BOC (pdfplumber), backfill, fiches, RSS
  web/            Frontend Next.js 14
  notifications/  Alertes multi-canal (Celery + Twilio)
infra/            Terraform · Kubernetes · Helm · Docker
shared/schemas/   Schémas Pydantic / Zod partagés
tests/            Intégration (testcontainers) + E2E (Playwright)
docs/             Documentation MkDocs
spike-data/       Spike données (BOC)  — validé
spike-ml/         Spike prédictions ML — en cours
```

## Architecture (rappel v1.1)

Batch quotidien (cron/Celery beat) → parsing BOC → base (MongoDB/PostgreSQL) →
cache Redis (pub/sub) pour le temps réel léger. **Pas de message broker** en v1
(débit réel ~1 évén./s, cf. DECISIONS.md).
