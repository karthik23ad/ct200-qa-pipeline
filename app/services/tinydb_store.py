"""
NoSQL store for LLM-generated test cases.

We use TinyDB (a JSON-file-backed document store) instead of MongoDB.
Justification (see APPROACH.md for the full version): this assignment
doesn't require concurrent writers, horizontal scale, or a persistent
server process for the NoSQL layer - a JSON document store gives us the
same "schemaless document" model MongoDB would, with zero infra to run
or explain during a live walkthrough. It would NOT be an appropriate
choice for production or for concurrent multi-user writes (TinyDB has
no real locking/transaction story) - that's the known limitation.
"""
import os
from tinydb import TinyDB, Query

DB_PATH = os.environ.get("TINYDB_PATH", "tinydb_store.json")
_db = TinyDB(DB_PATH)
_generations = _db.table("generations")


def save_generation(record: dict):
    _generations.insert(record)


def get_generation(generation_id: str):
    Gen = Query()
    return _generations.get(Gen.id == generation_id)


def get_generations_by_selection(selection_id: int):
    Gen = Query()
    return _generations.search(Gen.selection_id == selection_id)


def get_generations_by_node(node_id: int):
    Gen = Query()
    return _generations.search(Gen.source_node_ids.any([node_id]))
