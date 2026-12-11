"""LangGraph checkpointer construction.

``langgraph-checkpoint-mongodb`` always issues ``create_index`` for the TTL index and
MongoDB rejects it when an index with the same key but a different
``expireAfterSeconds`` exists (code 85, IndexOptionsConflict). That would crash
startup whenever the configured TTL changes. We reconcile the TTL with ``collMod``
first, so changing ``AGENT_CHECKPOINT_TTL_SECONDS`` is a safe configuration change.
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.mongodb import MongoDBSaver
from pymongo import MongoClient
from pymongo.database import Database

logger = logging.getLogger(__name__)

CHECKPOINT_COLLECTION = "agent_checkpoints"
WRITES_COLLECTION = "agent_checkpoint_writes"
_TTL_KEY = {"created_at": 1}


def reconcile_ttl_index(db: Database, collection: str, ttl_seconds: int) -> bool:
    """Align an existing ``created_at`` TTL index with ``ttl_seconds``.

    Returns True when an index was modified. A missing collection or index is left
    for the saver to create.
    """

    if collection not in db.list_collection_names():
        return False
    for index in db[collection].list_indexes():
        if dict(index["key"]) != _TTL_KEY:
            continue
        if index.get("expireAfterSeconds") == ttl_seconds:
            return False
        db.command(
            {
                "collMod": collection,
                "index": {"name": index["name"], "expireAfterSeconds": ttl_seconds},
            }
        )
        logger.info("Updated checkpoint TTL on %s to %ss", collection, ttl_seconds)
        return True
    return False


@contextmanager
def mongo_checkpointer(uri: str, db_name: str, ttl_seconds: int) -> Iterator[MongoDBSaver]:
    client: MongoClient = MongoClient(uri, serverSelectionTimeoutMS=5000)
    try:
        db = client[db_name]
        for collection in (CHECKPOINT_COLLECTION, WRITES_COLLECTION):
            reconcile_ttl_index(db, collection, ttl_seconds)
        yield MongoDBSaver(
            client,
            db_name,
            checkpoint_collection_name=CHECKPOINT_COLLECTION,
            writes_collection_name=WRITES_COLLECTION,
            ttl=ttl_seconds,
        )
    finally:
        client.close()
