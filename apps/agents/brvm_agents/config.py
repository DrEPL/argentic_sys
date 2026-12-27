"""Configuration des agents BRVM (connexion MongoDB, alignée sur docker-compose)."""

from __future__ import annotations

import os

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/brvm")
MONGO_DB = os.getenv("MONGO_DB", "brvm")

# Taux sans risque annuel (bons du Trésor UEMOA ~ 3,5 %) — pour le ratio de Sharpe.
RISK_FREE_ANNUAL = float(os.getenv("RISK_FREE_ANNUAL", "0.035"))
TRADING_DAYS = 252

# Batch du soir (taskiq, broker Redis).
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

# Alertes internes par email. Sans identifiants, les alertes attendent dans MongoDB.
SMTP_HOST = os.getenv("SMTP_HOST") or "smtp.gmail.com"
SMTP_PORT = int(os.getenv("SMTP_PORT") or 587)  # STARTTLS
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
ALERTES_DESTINATAIRE = os.getenv("ALERTES_DESTINATAIRE") or SMTP_USER
