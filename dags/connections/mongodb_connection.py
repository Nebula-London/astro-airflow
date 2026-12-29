
"""MongoDB connection utilities.

Read the MongoDB URI from the Airflow Variable `mongodb_uri`,
with an environment variable fallback (`MONGODB_URI`).

Database and collection names can be supplied by the caller or
configured using environment variables.
"""
from __future__ import annotations

import logging
import os

from airflow.sdk import Variable
from pymongo import MongoClient
from pymongo.collection import Collection

_LOGGER = logging.getLogger(__name__)

MONGODB_URI_VARIABLE = "mongodb_uri"


def read_mongodb_uri() -> str:
    """Read the MongoDB URI from Airflow Variable or environment."""
    uri = ""

    try:
        uri = Variable.get(MONGODB_URI_VARIABLE, default="")
    except Exception as exc:  # noqa: BLE001 - local/dev fallback
        _LOGGER.info(
            "Airflow Variable %s is unavailable (%s); "
            "using the environment fallback",
            MONGODB_URI_VARIABLE,
            exc,
        )

    if not uri:
        uri = os.environ.get("MONGODB_URI", "")

    uri = uri.strip()

    if not uri:
        raise ValueError(
            "MongoDB URI is not configured. Set the Airflow Variable "
            f"'{MONGODB_URI_VARIABLE}' or the environment variable "
            "'MONGODB_URI'."
        )

    return uri


def get_mongodb_client() -> MongoClient:
    """Create and verify a MongoDB client."""
    uri = read_mongodb_uri()

    client = MongoClient(
        uri,
        serverSelectionTimeoutMS=5000,
        connectTimeoutMS=5000,
    )

    try:
        client.admin.command("ping")
        _LOGGER.info("Successfully connected to MongoDB")
        return client
    except Exception:
        client.close()
        _LOGGER.exception("MongoDB connection failed")
        raise


def get_mongodb_collection(
    client: MongoClient,
    database_name: str | None = None,
    collection_name: str | None = None,
) -> Collection:
    """Return the requested MongoDB collection."""
    database_name = (
        database_name or os.environ.get("MONGODB_DATABASE", "")
    ).strip()

    collection_name = (
        collection_name or os.environ.get("MONGODB_COLLECTION", "")
    ).strip()

    if not database_name:
        raise ValueError(
            "MongoDB database name is missing. Supply database_name "
            "or set MONGODB_DATABASE."
        )

    if not collection_name:
        raise ValueError(
            "MongoDB collection name is missing. Supply collection_name "
            "or set MONGODB_COLLECTION."
        )

    return client[database_name][collection_name]
