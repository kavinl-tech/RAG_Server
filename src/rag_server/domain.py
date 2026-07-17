from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np


PUBLIC_OWNER_ID = "__public__"


@dataclass(slots=True)
class ParsedSection:
    text: str
    source: str
    kind: str = "text"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ChunkDraft:
    text: str
    source: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ChunkRecord:
    chunk_id: int
    document_id: str
    owner_user_id: str
    namespace: str
    ordinal: int
    text: str
    source: str
    metadata: dict[str, Any]
    embedding: np.ndarray


@dataclass(slots=True)
class RetrievalHit:
    chunk: ChunkRecord
    score: float
    rank: int = 0
    retrieval_method: str = ""


@dataclass(slots=True)
class IngestResult:
    document_id: str
    filename: str
    chunks_created: int
    deduplicated: bool = False
