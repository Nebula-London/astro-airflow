"""Create the job scraper database, collection, index and app user on first start.

Run by the ``mongodb-init`` service in ``mongodb/docker-compose.yaml`` after
the ``mongodb`` container becomes healthy. Reads the same credentials the
``mongodb`` service uses:

* ``MONGO_ROOT_USERNAME`` / ``MONGO_ROOT_PASSWORD`` -- root credentials for
  the ``--auth`` mongod (from ``mongodb/.env``).
* ``MONGO_APP_USERNAME`` / ``MONGO_APP_PASSWORD`` -- optional dedicated app
  user created with ``readWrite`` on ``jobscrapperdb`` so the DAG can connect
  without root rights. Leave empty to skip creation.

Everything here is idempotent: the database, collection, unique ``uid``
index and app user are only created (or updated) when missing.
"""
from __future__ import annotations

import os
import sys
import time

from pymongo import MongoClient
from pymongo.errors import PyMongoError

DATABASE_NAME = "jobscrapperdb"
COLLECTION_NAME = "jobservejobs"
HOST = os.environ.get("MONGO_HOST", "mongodb")
PORT = int(os.environ.get("MONGO_PORT", "27017"))
MAX_ATTEMPTS = 30
ATTEMPT_DELAY_SECONDS = 2


def read_credentials() -> tuple[str, str]:
    """Read the root credentials required by the ``--auth`` mongod."""
    username = os.environ.get("MONGO_ROOT_USERNAME", "").strip()
    password = os.environ.get("MONGO_ROOT_PASSWORD", "").strip()
    if not username or not password:
        raise SystemExit(
            "MONGO_ROOT_USERNAME and MONGO_ROOT_PASSWORD must be set "
            "(copy mongodb/.env.example to mongodb/.env)."
        )
    return username, password


def read_app_credentials() -> tuple[str, str] | None:
    """Read the optional app user credentials; ``None`` when unset."""
    username = os.environ.get("MONGO_APP_USERNAME", "").strip()
    password = os.environ.get("MONGO_APP_PASSWORD", "").strip()
    if not username and not password:
        return None
    if not username or not password:
        print(
            "Skipping app user: both MONGO_APP_USERNAME and "
            "MONGO_APP_PASSWORD must be set."
        )
        return None
    return username, password


def connect(username: str, password: str) -> MongoClient:
    """Connect to mongod, retrying until it accepts authentication."""
    uri = f"mongodb://{username}:{password}@{HOST}:{PORT}/?authSource=admin"
    last_error: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        try:
            client.admin.command("ping")
            return client
        except PyMongoError as exc:
            last_error = exc
            client.close()
            print(f"Waiting for MongoDB at {HOST}:{PORT} ({attempt}/{MAX_ATTEMPTS})")
            time.sleep(ATTEMPT_DELAY_SECONDS)
    raise SystemExit(f"Could not reach MongoDB at {HOST}:{PORT}: {last_error}")


def ensure_collection(client: MongoClient) -> None:
    """Create the database, collection and unique uid index when missing."""
    collection = client[DATABASE_NAME][COLLECTION_NAME]
    index_names = collection.index_information()
    if "uid_1" not in index_names:
        collection.create_index("uid", unique=True)
        print(f"Created unique index uid_1 on {DATABASE_NAME}.{COLLECTION_NAME}")
    else:
        print(f"Index uid_1 already exists on {DATABASE_NAME}.{COLLECTION_NAME}")
    print(f"Ready: {DATABASE_NAME}.{COLLECTION_NAME} ({collection.count_documents({})} document(s))")


def ensure_app_user(client: MongoClient) -> None:
    """Create (or refresh) the app user with readWrite on the target database.

    The DAG connects with this user via authSource=<database>, so it never
    needs root rights. Re-running updates the password and roles to match
    ``mongodb/.env``.
    """
    credentials = read_app_credentials()
    if credentials is None:
        print("App user not configured; skipping (set MONGO_APP_USERNAME / MONGO_APP_PASSWORD)")
        return

    username, password = credentials
    database = client[DATABASE_NAME]
    roles = [{"role": "readWrite", "db": DATABASE_NAME}]
    info = database.command("usersInfo", {"user": username, "db": DATABASE_NAME})
    if info.get("users"):
        database.command("updateUser", username, pwd=password, roles=roles)
        print(f"Updated app user {username!r} with readWrite on {DATABASE_NAME}")
    else:
        database.command("createUser", username, pwd=password, roles=roles)
        print(f"Created app user {username!r} with readWrite on {DATABASE_NAME}")


def main() -> None:
    """Entry point for the init container."""
    username, password = read_credentials()
    client = connect(username, password)
    try:
        ensure_collection(client)
        ensure_app_user(client)
    finally:
        client.close()


if __name__ == "__main__":
    try:
        main()
    except PyMongoError as exc:
        print(f"MongoDB initialisation failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
