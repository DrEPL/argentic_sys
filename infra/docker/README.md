# infra/docker — Conteneurisation

## Développement local

Le `docker-compose.yml` (à la **racine** du dépôt) lance la couche « Mémoire » (CDC §4.1) :

| Service | Image | Rôle | Port hôte |
|---|---|---|---|
| **mongodb** | `mongo:7` | Données de marché (CDC §4.4) | 27017 |
| **redis** | `redis:7-alpine` | Cache + pub/sub temps réel | 6379 |
| **qdrant** | `qdrant/qdrant` | Base vectorielle (RAG, Phase 3) | 6333 / 6334 |
| **minio** | `minio/minio` | Stockage objet S3 (PDF bruts, exports, artefacts ML) | 9000 (API) / 9001 (console) |
| **mongo-express** | `mongo-express:1.0.2` | Client web MongoDB | 8081 |

### Interfaces web (dans le navigateur)

- **MongoDB (mongo-express)** : http://localhost:8081
- **MinIO (console)** : http://localhost:9001 — identifiants par défaut `minioadmin` / `minioadmin`

### Démarrer

```bash
cp .env.example .env          # une fois (ports / URLs)
docker compose up -d          # démarre les 3 bases en arrière-plan
docker compose ps             # vérifier l'état (healthy)
docker compose down           # arrêter (les données restent dans les volumes)
docker compose down -v        # arrêter ET effacer les données
```

Les données persistent dans des volumes nommés (`mongo_data`, `redis_data`, `qdrant_data`).

## Images des applications

Chaque app porte son `Dockerfile` (ex. `apps/scraper/Dockerfile`). Le scraper est un
**batch** (pas un service permanent) :

```bash
docker build -t brvm-scraper apps/scraper
docker run --rm -v "$PWD/data:/app/data" brvm-scraper --date 2026-07-16
```

Les services applicatifs seront ajoutés au compose au fur et à mesure qu'ils sont
branchés aux bases.

_NB v1.1 : pas de Kafka (voir DECISIONS.md)._
