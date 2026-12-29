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
from .models import Bond, DailyBar, StockQuote

DU_BOC = {"source.key": {"$regex": "^boc/"}}  # filtre des documents lus dans un BOC


class MongoStore:
    """Écrit les cotations dans MongoDB (collection market_data), en upsert idempotent.

    Clé naturelle (ticker, date) : ré-ingérer une séance met à jour sans doublonner.
    """

    def __init__(
        self,
        uri: str = MONGO_URI,
        db_name: str = MONGO_DB,
        collection: str = MONGO_COLLECTION_MARKET,
        key_fields: tuple[str, ...] = ("ticker", "date"),
    ) -> None:
        self._client: MongoClient = MongoClient(uri)
        self.collection = self._client[db_name][collection]
        self.collection.create_index([(f, ASCENDING) for f in key_fields], unique=True)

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

    def save_bars(self, bars: list[DailyBar], source: dict | None = None) -> dict[str, int]:
        """Upsert des barres OHLCV (backfill historique). Retourne {inserted, updated}."""
        if not bars:
            return {"inserted": 0, "updated": 0}
        ops: list[UpdateOne] = []
        for bar in bars:
            doc = bar.model_dump()
            doc["date"] = datetime(bar.date.year, bar.date.month, bar.date.day)
            if source is not None:
                doc["source"] = source
            ops.append(
                UpdateOne({"ticker": bar.ticker, "date": doc["date"]}, {"$set": doc}, upsert=True)
            )
        result = self.collection.bulk_write(ops, ordered=False)
        return {"inserted": result.upserted_count, "updated": result.modified_count}

    def delete_stale_bars(self, bars: list[DailyBar]) -> int:
        """Supprime les barres d'un titre absentes de ``bars``, sur la période couverte.

        Évite de mélanger deux sources (séances écartées, cours non ajustés). Les barres
        antérieures à la première séance de ``bars`` et celles du BOC sont conservées. Retourne le
        nombre supprimé.
        """
        if not bars:
            return 0
        dates = [datetime(b.date.year, b.date.month, b.date.day) for b in bars]
        result = self.collection.delete_many(
            {
                "ticker": bars[0].ticker,
                "date": {"$gte": min(dates), "$nin": dates},
                "$nor": [DU_BOC],
            }
        )
        return result.deleted_count

    def save_bonds(self, bonds: list[Bond], source: dict | None = None) -> dict[str, int]:
        """Upsert des fiches obligataires (clé code+date). Retourne {inserted, updated}."""
        if not bonds:
            return {"inserted": 0, "updated": 0}
        ops: list[UpdateOne] = []
        for bond in bonds:
            doc = bond.model_dump()
            doc["date"] = datetime(bond.date.year, bond.date.month, bond.date.day)
            if source is not None:
                doc["source"] = source
            ops.append(
                UpdateOne({"code": bond.code, "date": doc["date"]}, {"$set": doc}, upsert=True)
            )
        result = self.collection.bulk_write(ops, ordered=False)
        return {"inserted": result.upserted_count, "updated": result.modified_count}

    def count(self) -> int:
        """Nombre total de documents stockés."""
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

    def save_object(
        self, key: str, data: bytes, content_type: str = "application/octet-stream"
    ) -> str:
        """Stocke des octets sous ``key``. Retourne la clé."""
        self._client.put_object(
            self.bucket, key, io.BytesIO(data), length=len(data), content_type=content_type
        )
        return key

    def save_boc(self, day: Date, pdf_bytes: bytes) -> str:
        """Stocke le PDF du BOC sous ``boc/AAAAMMJJ.pdf``. Retourne la clé."""
        return self.save_object(f"boc/{day:%Y%m%d}.pdf", pdf_bytes, "application/pdf")

    def uri(self, key: str) -> str:
        """Référence stable de l'objet (``s3://bucket/clé``), portable entre environnements."""
        return f"s3://{self.bucket}/{key}"

    def source(self, key: str) -> dict:
        """Référence de lignage {bucket, key, uri} à stocker avec les données parsées."""
        return {"bucket": self.bucket, "key": key, "uri": self.uri(key)}

    def presigned_url(self, key: str, expires: timedelta = timedelta(hours=1)) -> str:
        """Lien HTTP temporaire pour ouvrir/télécharger l'objet (expire après ``expires``).

        À générer À LA DEMANDE (jamais stocker : le lien expire). Usage : bouton
        « voir le bulletin source » côté dashboard/API.
        """
        return self._client.presigned_get_object(self.bucket, key, expires=expires)
