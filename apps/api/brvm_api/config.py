"""Configuration de l'API (MongoDB, aligné sur docker-compose, et signature des jetons)."""

from __future__ import annotations

import os

MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/brvm")
MONGO_DB = os.getenv("MONGO_DB", "brvm")
# Signe les jetons d'accès : qui la connaît peut se connecter à la place de n'importe qui.
JWT_SECRET = os.getenv("JWT_SECRET", "")
