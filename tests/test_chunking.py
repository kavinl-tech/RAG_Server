from __future__ import annotations

import numpy as np

from rag_server.chunking import SemanticChunker
from rag_server.config import Settings
from rag_server.domain import ParsedSection


class TopicEmbedder:
    def embed(self, texts):
        rows = []
        for text in texts:
            if "苹果" in text or "水果" in text:
                rows.append([1.0, 0.0])
            else:
                rows.append([0.0, 1.0])
        return np.asarray(rows, dtype=np.float32)


def test_semantic_chunker_splits_topic_boundary(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        semantic_min_chunk_chars=50,
        semantic_max_chunk_chars=300,
        semantic_overlap_units=0,
        semantic_breakpoint_percentile=25,
    )
    section = ParsedSection(
        text=(
            "苹果是一种常见水果，富含膳食纤维并且适合作为日常食物。" * 2
            + "\n\n"
            + "水果供应链需要关注采摘、运输、冷藏以及销售环节。" * 2
            + "\n\n"
            + "数据库事务需要满足一致性，失败时通常要执行回滚操作。" * 2
            + "\n\n"
            + "数据库索引可以减少查询扫描范围，但会增加写入维护成本。" * 2
        ),
        source="demo.md",
    )

    chunks = SemanticChunker(TopicEmbedder(), settings).chunk_sections([section])

    assert len(chunks) == 2
    assert "苹果" in chunks[0].text
    assert "数据库" in chunks[1].text


def test_semantic_chunker_enforces_hard_maximum(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        semantic_min_chunk_chars=50,
        semantic_max_chunk_chars=200,
        semantic_overlap_units=0,
    )
    section = ParsedSection(text="很长的连续文本" * 100, source="long.txt")

    chunks = SemanticChunker(TopicEmbedder(), settings).chunk_sections([section])

    assert len(chunks) > 1
    assert all(len(chunk.text) <= 200 for chunk in chunks)

