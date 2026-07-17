from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np

from .domain import PUBLIC_OWNER_ID, ChunkDraft, ChunkRecord


def _timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class SQLiteStore:
    def __init__(
        self,
        path: Path,
        legacy_document_owner: Literal["public", "admin"] = "public",
    ):
        self.path = path
        self._legacy_document_owner = legacy_document_owner
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(path, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.execute("PRAGMA foreign_keys=ON")
        self._initialize()

    def _table_exists(self, table: str) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (table,),
        ).fetchone()
        return row is not None

    def _columns(self, table: str) -> set[str]:
        return {
            row["name"]
            for row in self._connection.execute(f"PRAGMA table_info({table})").fetchall()
        }

    def _legacy_owner_id(self) -> str:
        if self._legacy_document_owner == "admin" and self._table_exists("users"):
            row = self._connection.execute(
                """
                SELECT user_id FROM users
                WHERE role = 'admin' AND enabled = 1
                ORDER BY created_at, username COLLATE NOCASE
                LIMIT 1
                """
            ).fetchone()
            if row is not None:
                return str(row["user_id"])
        return PUBLIC_OWNER_ID

    @staticmethod
    def _current_document_schema(
        documents_table: str = "documents",
        chunks_table: str = "chunks",
    ) -> str:
        return f"""
            CREATE TABLE IF NOT EXISTS {documents_table} (
                document_id TEXT PRIMARY KEY,
                owner_user_id TEXT NOT NULL,
                namespace TEXT NOT NULL,
                filename TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(owner_user_id, namespace, sha256)
            );

            CREATE TABLE IF NOT EXISTS {chunks_table} (
                chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id TEXT NOT NULL REFERENCES {documents_table}(document_id)
                    ON DELETE CASCADE,
                owner_user_id TEXT NOT NULL,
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

    def _migrate_legacy_documents(self) -> None:
        document_columns = self._columns("documents")
        chunk_columns = self._columns("chunks")
        if "owner_user_id" in document_columns and "owner_user_id" in chunk_columns:
            return

        fallback_owner = self._legacy_owner_id()
        document_owner_expression = (
            "COALESCE(NULLIF(owner_user_id, ''), ?)"
            if "owner_user_id" in document_columns
            else "?"
        )

        self._connection.commit()
        self._connection.execute("PRAGMA foreign_keys=OFF")
        try:
            self._connection.execute("BEGIN IMMEDIATE")
            self._connection.executescript(
                self._current_document_schema("documents_v2", "chunks_v2")
            )
            self._connection.execute(
                f"""
                INSERT INTO documents_v2 (
                    document_id, owner_user_id, namespace, filename, sha256,
                    metadata_json, status, created_at
                )
                SELECT document_id, {document_owner_expression}, namespace,
                       filename, sha256, metadata_json, status, created_at
                FROM documents
                """,
                (fallback_owner,),
            )
            self._connection.execute(
                """
                INSERT INTO chunks_v2 (
                    chunk_id, document_id, owner_user_id, namespace, ordinal,
                    text, source, metadata_json, embedding, embedding_dim
                )
                SELECT c.chunk_id, c.document_id, d.owner_user_id, c.namespace,
                       c.ordinal, c.text, c.source, c.metadata_json,
                       c.embedding, c.embedding_dim
                FROM chunks AS c
                JOIN documents_v2 AS d ON d.document_id = c.document_id
                """
            )
            self._connection.execute("DROP TABLE chunks")
            self._connection.execute("DROP TABLE documents")
            self._connection.execute("ALTER TABLE documents_v2 RENAME TO documents")
            self._connection.execute("ALTER TABLE chunks_v2 RENAME TO chunks")
            self._connection.commit()
        except Exception:
            self._connection.rollback()
            raise
        finally:
            self._connection.execute("PRAGMA foreign_keys=ON")

    def _initialize(self) -> None:
        with self._lock:
            if not self._table_exists("documents"):
                with self._connection:
                    self._connection.executescript(self._current_document_schema())
            else:
                self._migrate_legacy_documents()

            with self._connection:
                self._connection.executescript(
                    """
                    CREATE INDEX IF NOT EXISTS idx_documents_owner_namespace
                        ON documents(owner_user_id, namespace);
                    CREATE INDEX IF NOT EXISTS idx_chunks_owner_namespace
                        ON chunks(owner_user_id, namespace);

                    CREATE TABLE IF NOT EXISTS conversations (
                        conversation_id TEXT PRIMARY KEY,
                        owner_user_id TEXT NOT NULL,
                        namespace TEXT NOT NULL,
                        title TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS messages (
                        message_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id)
                            ON DELETE CASCADE,
                        role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                        content TEXT NOT NULL,
                        citations_json TEXT NOT NULL DEFAULT '[]',
                        created_at TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_conversations_owner_updated
                        ON conversations(owner_user_id, updated_at DESC);
                    CREATE INDEX IF NOT EXISTS idx_messages_conversation
                        ON messages(conversation_id, message_id);
                    """
                )

    def find_document_by_hash(
        self,
        owner_user_id: str,
        namespace: str,
        sha256: str,
    ) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT * FROM documents
                WHERE owner_user_id = ? AND namespace = ? AND sha256 = ?
                """,
                (owner_user_id, namespace, sha256),
            ).fetchone()
        return dict(row) if row else None

    def add_document(
        self,
        *,
        document_id: str,
        owner_user_id: str,
        namespace: str,
        filename: str,
        sha256: str,
        metadata: dict[str, Any],
        chunks: list[ChunkDraft],
        embeddings: np.ndarray,
    ) -> None:
        if len(chunks) != embeddings.shape[0]:
            raise ValueError("chunk and embedding counts differ")

        now = _timestamp()
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO documents (
                    document_id, owner_user_id, namespace, filename, sha256,
                    metadata_json, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'ready', ?)
                """,
                (
                    document_id,
                    owner_user_id,
                    namespace,
                    filename,
                    sha256,
                    json.dumps(metadata, ensure_ascii=False),
                    now,
                ),
            )
            for ordinal, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
                vector = np.asarray(embedding, dtype=np.float32)
                self._connection.execute(
                    """
                    INSERT INTO chunks (
                        document_id, owner_user_id, namespace, ordinal, text,
                        source, metadata_json, embedding, embedding_dim
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        document_id,
                        owner_user_id,
                        namespace,
                        ordinal,
                        chunk.text,
                        chunk.source,
                        json.dumps(chunk.metadata, ensure_ascii=False),
                        vector.tobytes(),
                        int(vector.shape[0]),
                    ),
                )

    def load_chunks(self) -> list[ChunkRecord]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT c.* FROM chunks AS c
                JOIN documents AS d ON d.document_id = c.document_id
                WHERE d.status = 'ready'
                ORDER BY c.chunk_id
                """
            ).fetchall()

        records: list[ChunkRecord] = []
        for row in rows:
            vector = np.frombuffer(row["embedding"], dtype=np.float32).copy()
            if vector.shape[0] != row["embedding_dim"]:
                raise ValueError(f"invalid embedding blob for chunk {row['chunk_id']}")
            records.append(
                ChunkRecord(
                    chunk_id=row["chunk_id"],
                    document_id=row["document_id"],
                    owner_user_id=row["owner_user_id"],
                    namespace=row["namespace"],
                    ordinal=row["ordinal"],
                    text=row["text"],
                    source=row["source"],
                    metadata=json.loads(row["metadata_json"]),
                    embedding=vector,
                )
            )
        return records

    @staticmethod
    def _visible_owners(owner_user_id: str, include_public: bool) -> list[str]:
        owners = [owner_user_id]
        if include_public and owner_user_id != PUBLIC_OWNER_ID:
            owners.append(PUBLIC_OWNER_ID)
        return owners

    def list_documents(
        self,
        owner_user_id: str,
        namespace: str | None = None,
        *,
        include_public: bool = True,
    ) -> list[dict[str, Any]]:
        owners = self._visible_owners(owner_user_id, include_public)
        placeholders = ",".join("?" for _ in owners)
        query = f"""
            SELECT d.*, COUNT(c.chunk_id) AS chunk_count
            FROM documents AS d
            LEFT JOIN chunks AS c ON c.document_id = d.document_id
            WHERE d.owner_user_id IN ({placeholders})
        """
        parameters: list[Any] = list(owners)
        if namespace:
            query += " AND d.namespace = ?"
            parameters.append(namespace)
        query += " GROUP BY d.document_id ORDER BY d.created_at DESC"

        with self._lock:
            rows = self._connection.execute(query, tuple(parameters)).fetchall()
        results = []
        for row in rows:
            item = dict(row)
            item["metadata"] = json.loads(item.pop("metadata_json"))
            item["scope"] = (
                "public" if item["owner_user_id"] == PUBLIC_OWNER_ID else "personal"
            )
            results.append(item)
        return results

    def delete_document(
        self,
        document_id: str,
        owner_user_id: str,
        *,
        can_manage_public: bool = False,
    ) -> bool:
        allowed_owners = [owner_user_id]
        if can_manage_public and PUBLIC_OWNER_ID not in allowed_owners:
            allowed_owners.append(PUBLIC_OWNER_ID)
        placeholders = ",".join("?" for _ in allowed_owners)
        with self._lock, self._connection:
            cursor = self._connection.execute(
                f"""
                DELETE FROM documents
                WHERE document_id = ? AND owner_user_id IN ({placeholders})
                """,
                (document_id, *allowed_owners),
            )
        return cursor.rowcount > 0

    def document_owner(self, document_id: str) -> str | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT owner_user_id FROM documents WHERE document_id = ?",
                (document_id,),
            ).fetchone()
        return str(row["owner_user_id"]) if row else None

    def delete_owner_data(self, owner_user_id: str) -> None:
        if owner_user_id == PUBLIC_OWNER_ID:
            raise ValueError("public owner data cannot be removed as account data")
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM conversations WHERE owner_user_id = ?",
                (owner_user_id,),
            )
            self._connection.execute(
                "DELETE FROM documents WHERE owner_user_id = ?",
                (owner_user_id,),
            )

    def create_conversation(
        self,
        owner_user_id: str,
        namespace: str,
        title: str = "新对话",
    ) -> dict[str, Any]:
        conversation_id = str(uuid.uuid4())
        now = _timestamp()
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO conversations (
                    conversation_id, owner_user_id, namespace, title,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (conversation_id, owner_user_id, namespace, title, now, now),
            )
        return self.get_conversation(owner_user_id, conversation_id)

    def list_conversations(
        self,
        owner_user_id: str,
        namespace: str | None = None,
    ) -> list[dict[str, Any]]:
        query = """
            SELECT c.*, COUNT(m.message_id) AS message_count
            FROM conversations AS c
            LEFT JOIN messages AS m ON m.conversation_id = c.conversation_id
            WHERE c.owner_user_id = ?
        """
        parameters: list[Any] = [owner_user_id]
        if namespace:
            query += " AND c.namespace = ?"
            parameters.append(namespace)
        query += " GROUP BY c.conversation_id ORDER BY c.updated_at DESC"
        with self._lock:
            rows = self._connection.execute(query, tuple(parameters)).fetchall()
        return [dict(row) for row in rows]

    def get_conversation(
        self,
        owner_user_id: str,
        conversation_id: str,
    ) -> dict[str, Any]:
        with self._lock:
            conversation = self._connection.execute(
                """
                SELECT * FROM conversations
                WHERE conversation_id = ? AND owner_user_id = ?
                """,
                (conversation_id, owner_user_id),
            ).fetchone()
            if conversation is None:
                raise KeyError("conversation not found")
            rows = self._connection.execute(
                """
                SELECT message_id, role, content, citations_json, created_at
                FROM messages
                WHERE conversation_id = ?
                ORDER BY message_id
                """,
                (conversation_id,),
            ).fetchall()
        result = dict(conversation)
        result["messages"] = [
            {
                **dict(row),
                "citations": json.loads(row["citations_json"]),
            }
            for row in rows
        ]
        for message in result["messages"]:
            message.pop("citations_json", None)
        return result

    def append_exchange(
        self,
        owner_user_id: str,
        conversation_id: str,
        *,
        question: str,
        answer: str,
        citations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        with self._lock, self._connection:
            conversation = self._connection.execute(
                """
                SELECT title FROM conversations
                WHERE conversation_id = ? AND owner_user_id = ?
                """,
                (conversation_id, owner_user_id),
            ).fetchone()
            if conversation is None:
                raise KeyError("conversation not found")
            now = _timestamp()
            self._connection.execute(
                """
                INSERT INTO messages (
                    conversation_id, role, content, citations_json, created_at
                ) VALUES (?, 'user', ?, '[]', ?)
                """,
                (conversation_id, question, now),
            )
            self._connection.execute(
                """
                INSERT INTO messages (
                    conversation_id, role, content, citations_json, created_at
                ) VALUES (?, 'assistant', ?, ?, ?)
                """,
                (
                    conversation_id,
                    answer,
                    json.dumps(citations, ensure_ascii=False),
                    now,
                ),
            )
            title = conversation["title"]
            if title == "新对话":
                title = question.strip().replace("\n", " ")[:60] or "新对话"
            self._connection.execute(
                """
                UPDATE conversations SET title = ?, updated_at = ?
                WHERE conversation_id = ?
                """,
                (title, now, conversation_id),
            )
        return self.get_conversation(owner_user_id, conversation_id)

    def delete_conversation(
        self,
        owner_user_id: str,
        conversation_id: str,
    ) -> bool:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """
                DELETE FROM conversations
                WHERE conversation_id = ? AND owner_user_id = ?
                """,
                (conversation_id, owner_user_id),
            )
        return cursor.rowcount > 0

    def close(self) -> None:
        with self._lock:
            self._connection.close()
