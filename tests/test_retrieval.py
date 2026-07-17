from __future__ import annotations

import numpy as np

from rag_server.domain import PUBLIC_OWNER_ID, ChunkRecord, RetrievalHit
from rag_server.retrieval import BM25Index, reciprocal_rank_fusion


def chunk(chunk_id: int, text: str) -> ChunkRecord:
    return ChunkRecord(
        chunk_id=chunk_id,
        document_id=f"doc-{chunk_id}",
        owner_user_id=PUBLIC_OWNER_ID,
        namespace="test",
        ordinal=0,
        text=text,
        source=f"{chunk_id}.md",
        metadata={},
        embedding=np.asarray([1.0, 0.0], dtype=np.float32),
    )


def test_bm25_ranks_exact_technical_terms_first():
    chunks = [
        chunk(1, "FAISS 使用向量索引完成稠密检索"),
        chunk(2, "BM25 使用词频和逆文档频率进行稀疏检索"),
        chunk(3, "普通数据库事务处理"),
    ]

    hits = BM25Index(chunks).search(
        "BM25 稀疏检索",
        top_k=3,
    )

    assert hits[0].chunk.chunk_id == 2


def test_rrf_rewards_results_supported_by_both_retrievers():
    first, second, third = chunk(1, "a"), chunk(2, "b"), chunk(3, "c")
    sparse = [
        RetrievalHit(first, 9.0, 1, "bm25"),
        RetrievalHit(second, 8.0, 2, "bm25"),
    ]
    dense = [
        RetrievalHit(third, 0.9, 1, "dense"),
        RetrievalHit(second, 0.8, 2, "dense"),
    ]

    fused = reciprocal_rank_fusion([sparse, dense], k=60, top_k=3)

    assert fused[0].chunk.chunk_id == 2
