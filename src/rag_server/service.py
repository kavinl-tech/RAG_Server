from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import uuid
from typing import Any

from .chunking import SemanticChunker
from .config import Settings
from .domain import PUBLIC_OWNER_ID, IngestResult, RetrievalHit
from .parsers import ContentParser
from .providers import OpenAICompatibleProvider
from .retrieval import HybridIndex
from .storage import SQLiteStore


class RAGService:
    def __init__(
        self,
        settings: Settings,
        provider: OpenAICompatibleProvider,
    ):
        self.settings = settings
        self.provider = provider
        self.store = SQLiteStore(
            settings.sqlite_path,
            legacy_document_owner=settings.legacy_document_owner,
        )
        self.parser = ContentParser(settings, vision=provider)
        self.chunker = SemanticChunker(provider, settings)
        self.index = HybridIndex(settings.faiss_path, settings.rrf_k)
        self._write_lock = threading.RLock()
        self.rebuild_indexes()

    def rebuild_indexes(self) -> None:
        self.index.rebuild(self.store.load_chunks())

    def ingest(
        self,
        *,
        filename: str,
        data: bytes,
        owner_user_id: str,
        namespace: str,
        media_type: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> IngestResult:
        if not data:
            raise ValueError("empty upload")
        maximum_bytes = self.settings.upload_limit_mb * 1024 * 1024
        if len(data) > maximum_bytes:
            raise ValueError(
                f"upload exceeds {self.settings.upload_limit_mb} MB limit"
            )

        digest = hashlib.sha256(data).hexdigest()
        existing = self.store.find_document_by_hash(
            owner_user_id,
            namespace,
            digest,
        )
        if existing:
            return IngestResult(
                document_id=existing["document_id"],
                filename=filename,
                chunks_created=0,
                deduplicated=True,
            )

        sections = self.parser.parse(filename, data, media_type)
        chunks = self.chunker.chunk_sections(sections)
        if not chunks:
            raise ValueError("no searchable content could be extracted")

        # Copy upload-level metadata into every chunk so retrieval filters are
        # applied before evidence reaches the model.
        for chunk in chunks:
            chunk.metadata = {**(metadata or {}), **chunk.metadata}

        embeddings = self.provider.embed([chunk.text for chunk in chunks])
        document_id = str(uuid.uuid4())
        document_metadata = {
            **(metadata or {}),
            "content_type": media_type,
            "sha256": digest,
        }

        with self._write_lock:
            try:
                self.store.add_document(
                    document_id=document_id,
                    owner_user_id=owner_user_id,
                    namespace=namespace,
                    filename=filename,
                    sha256=digest,
                    metadata=document_metadata,
                    chunks=chunks,
                    embeddings=embeddings,
                )
            except sqlite3.IntegrityError:
                existing = self.store.find_document_by_hash(
                    owner_user_id,
                    namespace,
                    digest,
                )
                if not existing:
                    raise
                return IngestResult(
                    document_id=existing["document_id"],
                    filename=filename,
                    chunks_created=0,
                    deduplicated=True,
                )
            self.rebuild_indexes()

        return IngestResult(
            document_id=document_id,
            filename=filename,
            chunks_created=len(chunks),
        )

    def search(
        self,
        *,
        query: str,
        owner_user_id: str,
        namespace: str,
        mode: str,
        candidate_k: int | None = None,
        top_k: int | None = None,
        filters: dict[str, object] | None = None,
    ) -> list[RetrievalHit]:
        candidate_k = candidate_k or self.settings.default_candidate_k
        top_k = top_k or self.settings.default_top_k
        candidate_k = max(candidate_k, top_k)

        query_vector = None
        if mode in {"dense", "hybrid"}:
            query_vector = self.provider.embed([query])[0]

        return self.index.search(
            query=query,
            query_vector=query_vector,
            owner_user_id=owner_user_id,
            namespace=namespace,
            mode=mode,
            candidate_k=candidate_k,
            top_k=top_k,
            filters=filters,
        )

    def chat(
        self,
        *,
        question: str,
        owner_user_id: str,
        namespace: str,
        mode: str,
        candidate_k: int | None = None,
        top_k: int | None = None,
        filters: dict[str, object] | None = None,
    ) -> tuple[str, list[RetrievalHit]]:
        hits = self.search(
            query=question,
            owner_user_id=owner_user_id,
            namespace=namespace,
            mode=mode,
            candidate_k=candidate_k,
            top_k=top_k,
            filters=filters,
        )
        if not hits:
            return "现有知识库中没有检索到足以回答该问题的证据。", []

        context = self._build_context(hits)
        answer = self.provider.answer(question=question, context=context)
        return answer, hits

    @staticmethod
    def _build_context(hits: list[RetrievalHit]) -> str:
        blocks: list[str] = []
        for index, hit in enumerate(hits, start=1):
            location = json.dumps(hit.chunk.metadata, ensure_ascii=False)
            blocks.append(
                f"[S{index}]\n"
                f"source: {hit.chunk.source}\n"
                f"location: {location}\n"
                f"content:\n{hit.chunk.text}"
            )
        return "\n\n---\n\n".join(blocks)

    def list_documents(
        self,
        owner_user_id: str,
        namespace: str | None = None,
    ) -> list[dict[str, Any]]:
        return self.store.list_documents(
            owner_user_id,
            namespace,
            include_public=True,
        )

    def delete_document(
        self,
        document_id: str,
        owner_user_id: str,
        *,
        can_manage_public: bool = False,
    ) -> bool:
        with self._write_lock:
            document_owner = self.store.document_owner(document_id)
            if document_owner is None:
                return False
            allowed = document_owner == owner_user_id or (
                document_owner == PUBLIC_OWNER_ID and can_manage_public
            )
            if not allowed:
                raise PermissionError("document belongs to another account")
            deleted = self.store.delete_document(
                document_id,
                owner_user_id,
                can_manage_public=can_manage_public,
            )
            if deleted:
                self.rebuild_indexes()
        return deleted

    def delete_owner_data(self, owner_user_id: str) -> None:
        with self._write_lock:
            self.store.delete_owner_data(owner_user_id)
            self.rebuild_indexes()

    def create_conversation(
        self,
        owner_user_id: str,
        namespace: str,
        title: str = "新对话",
    ) -> dict[str, Any]:
        return self.store.create_conversation(
            owner_user_id,
            namespace,
            title.strip()[:80] or "新对话",
        )

    def list_conversations(
        self,
        owner_user_id: str,
        namespace: str | None = None,
    ) -> list[dict[str, Any]]:
        return self.store.list_conversations(owner_user_id, namespace)

    def get_conversation(
        self,
        owner_user_id: str,
        conversation_id: str,
    ) -> dict[str, Any]:
        return self.store.get_conversation(owner_user_id, conversation_id)

    def append_exchange(
        self,
        owner_user_id: str,
        conversation_id: str,
        *,
        question: str,
        answer: str,
        citations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return self.store.append_exchange(
            owner_user_id,
            conversation_id,
            question=question,
            answer=answer,
            citations=citations,
        )

    def delete_conversation(
        self,
        owner_user_id: str,
        conversation_id: str,
    ) -> bool:
        return self.store.delete_conversation(owner_user_id, conversation_id)

    def close(self) -> None:
        self.store.close()
