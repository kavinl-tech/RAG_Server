from __future__ import annotations

from rag_server.config import Settings
from rag_server.domain import PUBLIC_OWNER_ID
from rag_server.service import RAGService
from tests.fakes import FakeProvider


def test_ingest_search_deduplicate_and_delete(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        semantic_min_chunk_chars=50,
        semantic_max_chunk_chars=300,
        semantic_overlap_units=0,
    )
    settings.ensure_directories()
    service = RAGService(settings, FakeProvider())
    data = (
        "# RAG\n\nBM25 负责精确的稀疏检索。\n\n"
        "FAISS 负责高效的稠密向量检索。"
    ).encode("utf-8")

    first = service.ingest(
        filename="rag.md",
        data=data,
        owner_user_id=PUBLIC_OWNER_ID,
        namespace="test",
        media_type="text/markdown",
    )
    second = service.ingest(
        filename="rag-copy.md",
        data=data,
        owner_user_id=PUBLIC_OWNER_ID,
        namespace="test",
        media_type="text/markdown",
    )
    hits = service.search(
        query="BM25 稀疏检索",
        owner_user_id=PUBLIC_OWNER_ID,
        namespace="test",
        mode="bm25",
        top_k=3,
    )

    assert first.chunks_created >= 1
    assert second.deduplicated is True
    assert hits and "BM25" in hits[0].chunk.text
    assert service.delete_document(first.document_id, PUBLIC_OWNER_ID) is True
    assert service.list_documents(PUBLIC_OWNER_ID, "test") == []
    service.close()
