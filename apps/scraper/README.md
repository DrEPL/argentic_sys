# apps/scraper — Ingestion des données BRVM

Téléchargement et parsing du Bulletin Officiel de la Cote (source de référence), backfill historique, fiches sociétés (flottant), flux RSS.

**Stack** : Python · pdfplumber · requests
**Statut** : squelette. Extracteur validé dans `../spike-data/` (à productioniser).
_NB v1.1 : pas de Kafka (voir DECISIONS.md). Batch quotidien piloté par cron/Celery beat._
