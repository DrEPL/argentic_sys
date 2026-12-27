"""Configuration de l'API (connexion MongoDB, alignée sur docker-compose)."""

from __future__ import annotations

import os

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/brvm")
MONGO_DB = os.getenv("MONGO_DB", "brvm")
