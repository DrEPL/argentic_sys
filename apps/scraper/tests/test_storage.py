"""Tests d'intégration du stockage (nécessitent MongoDB + MinIO en marche).

Ignorés automatiquement si les services ne répondent pas (ex. CI sans docker),
et utilisent des collections/buckets de test qu'ils nettoient ensuite.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest

from brvm_scraper import DailyBar, MongoStore, ObjectStore, StockQuote, config


def _mongo_available() -> bool:
    from pymongo import MongoClient
    from pymongo.errors import PyMongoError

    try:
        MongoClient(config.MONGO_URI, serverSelectionTimeoutMS=800).admin.command("ping")
        return True
    except PyMongoError:
        return False


def _minio_available() -> bool:
    from minio import Minio

    try:
        Minio(
            config.MINIO_ENDPOINT,
            access_key=config.MINIO_ACCESS_KEY,
            secret_key=config.MINIO_SECRET_KEY,
            secure=config.MINIO_SECURE,
        ).list_buckets()
        return True
    except Exception:
        return False


needs_mongo = pytest.mark.skipif(not _mongo_available(), reason="MongoDB non disponible")
needs_minio = pytest.mark.skipif(not _minio_available(), reason="MinIO non disponible")


def _quote(ticker: str) -> StockQuote:
    return StockQuote(
        date=date(2000, 1, 3),
        ticker=ticker,
        nom="Test",
        cours_precedent=100,
        ouverture=100,
        cloture=102,
        variation_jour_pct=2.0,
        volume=1,
        valeur_transigee=1,
        cours_reference=100,
        variation_annee_pct=0,
    )


@needs_mongo
def test_mongo_upsert_idempotent() -> None:
    store = MongoStore(collection="market_data_test")
    store.collection.delete_many({})
    quotes = [_quote("TST1"), _quote("TST2")]
    source = {
        "bucket": "brvm-raw",
        "key": "boc/20000103.pdf",
        "uri": "s3://brvm-raw/boc/20000103.pdf",
    }

    first = store.save_quotes(quotes, source=source)
    assert first["inserted"] == 2

    second = store.save_quotes(quotes, source=source)  # ré-ingestion : aucun doublon
    assert second["inserted"] == 0
    assert store.collection.count_documents({}) == 2

    # La référence du fichier brut (MinIO) est tracée dans chaque cotation.
    doc = store.collection.find_one({"ticker": "TST1"})
    assert doc is not None
    assert doc["source"]["uri"] == "s3://brvm-raw/boc/20000103.pdf"

    store.collection.drop()
    store.close()


@needs_mongo
def test_mongo_supprime_barres_obsoletes() -> None:
    def bar(ticker: str, day: int) -> DailyBar:
        return DailyBar(
            date=date(2000, 1, day), ticker=ticker, open=1, high=1, low=1, close=1, volume=0
        )

    store = MongoStore(collection="ohlcv_daily_test")
    store.collection.delete_many({})
    store.save_bars([bar("TST1", 3), bar("TST1", 5), bar("TST1", 6), bar("TST2", 5)])

    du_boc = {"source": {"key": "boc/20000103.pdf"}}
    store.collection.update_one({"ticker": "TST1", "date": datetime(2000, 1, 3)}, {"$set": du_boc})

    # Nouvelle série de TST1 : le 5 disparaît ; le 3, lu dans un BOC, et TST2 sont conservés.
    assert store.delete_stale_bars([bar("TST1", 4), bar("TST1", 6)]) == 1
    restantes = {(d["ticker"], d["date"].day) for d in store.collection.find()}
    assert restantes == {("TST1", 3), ("TST1", 6), ("TST2", 5)}

    store.collection.drop()
    store.close()


@needs_minio
def test_minio_save_and_exists() -> None:
    store = ObjectStore(bucket="brvm-raw-test")
    key = store.save_boc(date(2000, 1, 3), b"%PDF-1.4 test")
    assert key == "boc/20000103.pdf"

    found = [o.object_name for o in store._client.list_objects("brvm-raw-test", recursive=True)]
    assert key in found

    store._client.remove_object("brvm-raw-test", key)


@needs_minio
def test_minio_presigned_url() -> None:
    store = ObjectStore(bucket="brvm-raw-test")
    key = store.save_boc(date(2000, 1, 3), b"%PDF-1.4 test")
    url = store.presigned_url(key)
    assert url.startswith("http")
    assert "brvm-raw-test" in url and "boc/20000103.pdf" in url
    store._client.remove_object("brvm-raw-test", key)
