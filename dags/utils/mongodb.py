"""Write JobServe JD documents to MongoDB.

The ``jobscrapperdb`` database holds one document per role in the
``jobservejobs`` collection. Each document keeps the same metadata columns
as the Oracle NoSQL row (``uid``, ``content_hash``, ``code``, ``slug``,
``permalink``, ``first_seen``, ``source_file``) and stores the full job dict
under ``document``. ``uid`` is unique, so pushes are idempotent upserts.
"""
from __future__ import annotations

import logging
from typing import Any

from pymongo import ReplaceOne
from pymongo.collection import Collection

from dags.connections.mongodb_connection import (
    get_mongodb_client,
    get_mongodb_collection,
)
from dags.utils.dedupe import load_state
from dags.utils.nosql import state_first_seen
from dags.utils.output import dated_name

_LOGGER = logging.getLogger(__name__)

UID_INDEX = "uid"


def build_document(job: dict, first_seen: str, source_file: str) -> dict:
    """Build one document matching the collection shape, with the full job nested."""
    return {
        "uid": job["uid"],
        "content_hash": job.get("hash", ""),
        "code": job.get("code", ""),
        "slug": job.get("slug", ""),
        "permalink": job.get("permalink", ""),
        "first_seen": first_seen,
        "source_file": source_file,
        "document": job,
    }


def ensure_uid_index(collection: Collection) -> None:
    """Create the unique ``uid`` index if it does not exist yet."""
    collection.create_index(UID_INDEX, unique=True)


def push_jobs(config: dict, jobs: list[dict]) -> int:
    """Upsert each new job into MongoDB and return the document count."""
    if not jobs:
        _LOGGER.info("No new JobServe roles to push to MongoDB")
        return 0

    database_name = str(config.get("mongodb_database") or "")
    collection_name = str(config.get("mongodb_collection") or "")
    state = load_state(config["state_file"])
    source_file = dated_name()

    operations = [
        ReplaceOne(
            {"uid": job["uid"]},
            build_document(job, state_first_seen(state, job["uid"]), source_file),
            upsert=True,
        )
        for job in jobs
    ]

    client = get_mongodb_client()
    try:
        collection = get_mongodb_collection(client, database_name, collection_name)
        ensure_uid_index(collection)
        result = collection.bulk_write(operations, ordered=False)
        _LOGGER.info(
            "Pushed %d document(s) to MongoDB %s.%s (upserted=%d, modified=%d)",
            len(jobs),
            database_name,
            collection_name,
            result.upserted_count,
            result.modified_count,
        )
        return len(jobs)
    finally:
        client.close()
