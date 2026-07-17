from __future__ import annotations

import json
import sqlite3

import numpy as np

from rag_server.auth import AuthService
from rag_server.domain import PUBLIC_OWNER_ID
from rag_server.storage import SQLiteStore


def _create_legacy_database(path) -> None:
    connection = sqlite3.connect(path)
    with connection:
        connection.executescript(
            """
            CREATE TABLE documents (
                document_id TEXT PRIMARY KEY,
                namespace TEXT NOT NULL,
                filename TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(namespace, sha256)
            );
            CREATE TABLE chunks (
                chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id TEXT NOT NULL REFERENCES documents(document_id)
                    ON DELETE CASCADE,
                namespace TEXT NOT NULL,
                ordinal INTEGER NOT NULL,
                text TEXT NOT NULL,
                source TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                embedding BLOB NOT NULL,
                embedding_dim INTEGER NOT NULL,
                UNIQUE(document_id, ordinal)
            );
            """
        )
        vector = np.asarray([1.0, 0.0], dtype=np.float32)
        connection.execute(
            """
            INSERT INTO documents VALUES (
                'legacy-doc', 'default', 'legacy.md', 'legacy-hash',
                '{}', 'ready', '2026-01-01T00:00:00+00:00'
            )
            """
        )
        connection.execute(
            """
            INSERT INTO chunks (
                document_id, namespace, ordinal, text, source, metadata_json,
                embedding, embedding_dim
            ) VALUES ('legacy-doc', 'default', 0, 'legacy text', 'legacy.md', ?, ?, 2)
            """,
            (json.dumps({}), vector.tobytes()),
        )
    connection.close()


def test_legacy_documents_migrate_to_public_scope(tmp_path):
    database = tmp_path / "rag.sqlite3"
    _create_legacy_database(database)

    store = SQLiteStore(database, legacy_document_owner="public")
    documents = store.list_documents(PUBLIC_OWNER_ID, "default")
    chunks = store.load_chunks()

    assert documents[0]["owner_user_id"] == PUBLIC_OWNER_ID
    assert documents[0]["scope"] == "public"
    assert chunks[0].owner_user_id == PUBLIC_OWNER_ID
    store.close()


def test_legacy_documents_can_migrate_to_first_admin(tmp_path):
    database = tmp_path / "rag.sqlite3"
    _create_legacy_database(database)
    auth = AuthService(database)
    admin = auth.create_user(
        username="admin",
        display_name="Administrator",
        password="correct-horse-admin-2026",
        role="admin",
    )
    auth.close()

    store = SQLiteStore(database, legacy_document_owner="admin")
    documents = store.list_documents(admin["user_id"], "default")

    assert documents[0]["owner_user_id"] == admin["user_id"]
    assert documents[0]["scope"] == "personal"
    assert store.load_chunks()[0].owner_user_id == admin["user_id"]
    store.close()
