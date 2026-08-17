"""Persistance des données ingérées : MongoDB (cotations) et MinIO (fichiers bruts)."""
from __future__ import annotations

import io
from datetime import date as Date
from datetime import datetime, timedelta

from minio import Minio
from pymongo import ASCENDING, MongoClient, UpdateOne

from .config import (
    MINIO_ACCESS_KEY,
    MINIO_BUCKET_RAW,
    MINIO_ENDPOINT,
    MINIO_SECRET_KEY,
    MINIO_SECURE,
    MONGO_COLLECTION_MARKET,
    MONGO_DB,
    MONGO_URI,
)
from .models import StockQuote


class MongoStore:
    """Écrit les cotations dans MongoDB (collection market_data), en upsert idempotent.

    Clé naturelle (ticker, date) : ré-ingérer une séance met à jour sans doublonner.
    """

    def __init__(
        self,
        uri: str = MONGO_URI,
        db_name: str = MONGO_DB,
        collection: str = MONGO_COLLECTION_MARKET,
    ) -> None:
        self._client: MongoClient = MongoClient(uri)
        self.collection = self._client[db_name][collection]
        self.collection.create_index([("ticker", ASCENDING), ("date", ASCENDING)], unique=True)

    def save_quotes(self, quotes: list[StockQuote], source: dict | None = None) -> dict[str, int]:
        """Upsert des cotations. Retourne {inserted, updated}.

        ``source`` : référence du fichier brut (MinIO), tracée dans chaque document pour
        relier une cotation à son BOC d'origine.
        """
        if not quotes:
            return {"inserted": 0, "updated": 0}
        ops: list[UpdateOne] = []
        for quote in quotes:
            doc = quote.model_dump()
            doc["date"] = datetime(quote.date.year, quote.date.month, quote.date.day)
            if source is not None:
                doc["source"] = source
            ops.append(
                UpdateOne({"ticker": quote.ticker, "date": doc["date"]}, {"$set": doc}, upsert=True)
            )
        result = self.collection.bulk_write(ops, ordered=False)
        return {"inserted": result.upserted_count, "updated": result.modified_count}

    def count(self) -> int:
        """Nombre total de cotations stockées."""
        return self.collection.count_documents({})

    def close(self) -> None:
        self._client.close()


class ObjectStore:
    """Stocke les fichiers bruts (BOC PDF) dans MinIO (S3-compatible)."""

    def __init__(
        self,
        endpoint: str = MINIO_ENDPOINT,
        access_key: str = MINIO_ACCESS_KEY,
        secret_key: str = MINIO_SECRET_KEY,
        secure: bool = MINIO_SECURE,
        bucket: str = MINIO_BUCKET_RAW,
    ) -> None:
        self._client = Minio(endpoint, access_key=access_key, secret_key=secret_key, secure=secure)
        self.bucket = bucket
        if not self._client.bucket_exists(bucket):
            self._client.make_bucket(bucket)

    def save_boc(self, day: Date, pdf_bytes: bytes) -> str:
        """Stocke le PDF du BOC sous la clé ``boc/AAAAMMJJ.pdf``. Retourne la clé."""
        key = f"boc/{day:%Y%m%d}.pdf"
        self._client.put_object(
            self.bucket,
            key,
            io.BytesIO(pdf_bytes),
            length=len(pdf_bytes),
            content_type="application/pdf",
        )
        return key

    def uri(self, key: str) -> str:
        """Référence stable de l'objet (``s3://bucket/clé``), portable entre environnements."""
        return f"s3://{self.bucket}/{key}"

    def presigned_url(self, key: str, expires: timedelta = timedelta(hours=1)) -> str:
        """Lien HTTP temporaire pour ouvrir/télécharger l'objet (expire après ``expires``).

        À générer À LA DEMANDE (jamais stocker : le lien expire). Usage : bouton
        « voir le bulletin source » côté dashboard/API.
        """
        return self._client.presigned_get_object(self.bucket, key, expires=expires)
