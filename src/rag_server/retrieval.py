from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from pathlib import Path

import faiss
import numpy as np

from .domain import PUBLIC_OWNER_ID, ChunkRecord, RetrievalHit


TOKEN_PATTERN = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_./:+#-]*|[\u4e00-\u9fff]+")
ScopeKey = tuple[str, str]


def tokenize(text: str) -> list[str]:
    """Mixed English-token and Chinese unigram/bigram tokenizer for BM25."""

    tokens: list[str] = []
    for segment in TOKEN_PATTERN.findall(text.lower()):
        if re.fullmatch(r"[\u4e00-\u9fff]+", segment):
            tokens.extend(segment)
            tokens.extend(segment[index : index + 2] for index in range(len(segment) - 1))
            if len(segment) <= 8:
                tokens.append(segment)
        else:
            tokens.append(segment)
    return tokens


def metadata_filter(filters: dict[str, object] | None) -> Callable[[ChunkRecord], bool]:
    if not filters:
        return lambda _: True

    def matches(chunk: ChunkRecord) -> bool:
        return all(chunk.metadata.get(key) == value for key, value in filters.items())

    return matches


class BM25Index:
    def __init__(self, chunks: Sequence[ChunkRecord], k1: float = 1.2, b: float = 0.75):
        self.chunks = list(chunks)
        self.k1 = k1
        self.b = b
        self.term_frequencies = [Counter(tokenize(chunk.text)) for chunk in self.chunks]
        self.lengths = [sum(frequencies.values()) for frequencies in self.term_frequencies]
        self.average_length = sum(self.lengths) / len(self.lengths) if self.lengths else 0.0
        document_frequency: Counter[str] = Counter()
        for frequencies in self.term_frequencies:
            document_frequency.update(frequencies.keys())
        self.document_frequency = document_frequency

    def search(
        self,
        query: str,
        *,
        top_k: int,
        filters: dict[str, object] | None = None,
    ) -> list[RetrievalHit]:
        if not self.chunks:
            return []
        query_terms = tokenize(query)
        if not query_terms:
            return []

        predicate = metadata_filter(filters)
        n_documents = len(self.chunks)
        scores: list[tuple[float, int]] = []
        for index, chunk in enumerate(self.chunks):
            if not predicate(chunk):
                continue
            score = 0.0
            length = self.lengths[index]
            frequencies = self.term_frequencies[index]
            for term in query_terms:
                frequency = frequencies.get(term, 0)
                if not frequency:
                    continue
                df = self.document_frequency[term]
                idf = math.log(1.0 + (n_documents - df + 0.5) / (df + 0.5))
                length_norm = 1.0 - self.b
                if self.average_length:
                    length_norm += self.b * length / self.average_length
                numerator = frequency * (self.k1 + 1.0)
                denominator = frequency + self.k1 * length_norm
                score += idf * numerator / denominator
            if score > 0:
                scores.append((score, index))

        scores.sort(reverse=True)
        return [
            RetrievalHit(
                chunk=self.chunks[index],
                score=score,
                rank=rank,
                retrieval_method="bm25",
            )
            for rank, (score, index) in enumerate(scores[:top_k], start=1)
        ]


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[RetrievalHit]],
    *,
    k: int = 60,
    top_k: int,
) -> list[RetrievalHit]:
    scores: defaultdict[int, float] = defaultdict(float)
    chunks: dict[int, ChunkRecord] = {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking, start=1):
            scores[hit.chunk.chunk_id] += 1.0 / (k + rank)
            chunks[hit.chunk.chunk_id] = hit.chunk

    ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)[:top_k]
    return [
        RetrievalHit(
            chunk=chunks[chunk_id],
            score=score,
            rank=rank,
            retrieval_method="hybrid_rrf",
        )
        for rank, (chunk_id, score) in enumerate(ordered, start=1)
    ]


class HybridIndex:
    """Thread-safe BM25 and FAISS indexes isolated by owner and namespace."""

    def __init__(self, faiss_directory: Path, rrf_k: int = 60):
        self.faiss_directory = faiss_directory
        self.faiss_directory.mkdir(parents=True, exist_ok=True)
        self.rrf_k = rrf_k
        self._lock = threading.RLock()
        self._chunks: dict[int, ChunkRecord] = {}
        self._bm25: dict[ScopeKey, BM25Index] = {}
        self._dense: dict[ScopeKey, faiss.IndexIDMap2] = {}

    def rebuild(self, chunks: Sequence[ChunkRecord]) -> None:
        chunks = list(chunks)
        by_scope: defaultdict[ScopeKey, list[ChunkRecord]] = defaultdict(list)
        for chunk in chunks:
            by_scope[(chunk.owner_user_id, chunk.namespace)].append(chunk)

        bm25_indexes: dict[ScopeKey, BM25Index] = {}
        dense_indexes: dict[ScopeKey, faiss.IndexIDMap2] = {}
        manifest: list[dict[str, str]] = []
        for (owner_user_id, namespace), scope_chunks in by_scope.items():
            dimensions = {chunk.embedding.shape[0] for chunk in scope_chunks}
            if len(dimensions) != 1:
                raise ValueError(
                    f"scope {(owner_user_id, namespace)!r} contains mixed embedding dimensions"
                )
            dimension = dimensions.pop()
            base = faiss.IndexFlatIP(dimension)
            index = faiss.IndexIDMap2(base)
            vectors = np.stack([chunk.embedding for chunk in scope_chunks]).astype(
                "float32"
            )
            ids = np.asarray(
                [chunk.chunk_id for chunk in scope_chunks], dtype=np.int64
            )
            index.add_with_ids(vectors, ids)
            scope = (owner_user_id, namespace)
            dense_indexes[scope] = index
            bm25_indexes[scope] = BM25Index(scope_chunks)

            scope_json = json.dumps(
                [owner_user_id, namespace],
                ensure_ascii=False,
                separators=(",", ":"),
            )
            filename = hashlib.sha256(scope_json.encode("utf-8")).hexdigest() + ".index"
            faiss.write_index(index, str(self.faiss_directory / filename))
            manifest.append(
                {
                    "owner_user_id": owner_user_id,
                    "namespace": namespace,
                    "filename": filename,
                }
            )

        manifest_path = self.faiss_directory / "manifest.json"
        temporary_path = self.faiss_directory / "manifest.json.tmp"
        temporary_path.write_text(
            json.dumps({"version": 2, "indexes": manifest}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary_path.replace(manifest_path)

        with self._lock:
            self._chunks = {chunk.chunk_id: chunk for chunk in chunks}
            self._bm25 = bm25_indexes
            self._dense = dense_indexes

    @staticmethod
    def _visible_scopes(owner_user_id: str, namespace: str) -> list[ScopeKey]:
        scopes = [(owner_user_id, namespace)]
        if owner_user_id != PUBLIC_OWNER_ID:
            scopes.append((PUBLIC_OWNER_ID, namespace))
        return scopes

    def search(
        self,
        *,
        query: str,
        query_vector: np.ndarray | None,
        owner_user_id: str,
        namespace: str,
        mode: str,
        candidate_k: int,
        top_k: int,
        filters: dict[str, object] | None = None,
    ) -> list[RetrievalHit]:
        if mode not in {"bm25", "dense", "hybrid"}:
            raise ValueError("mode must be bm25, dense, or hybrid")

        with self._lock:
            scopes = self._visible_scopes(owner_user_id, namespace)
            bm25_hits = (
                self._bm25_search(
                    query=query,
                    scopes=scopes,
                    top_k=candidate_k,
                    filters=filters,
                )
                if mode in {"bm25", "hybrid"}
                else []
            )
            dense_hits = (
                self._dense_search(
                    query_vector,
                    scopes=scopes,
                    top_k=candidate_k,
                    filters=filters,
                )
                if mode in {"dense", "hybrid"}
                else []
            )

        if mode == "bm25":
            return bm25_hits[:top_k]
        if mode == "dense":
            return dense_hits[:top_k]
        return reciprocal_rank_fusion(
            [bm25_hits, dense_hits],
            k=self.rrf_k,
            top_k=top_k,
        )

    def _bm25_search(
        self,
        *,
        query: str,
        scopes: Sequence[ScopeKey],
        top_k: int,
        filters: dict[str, object] | None,
    ) -> list[RetrievalHit]:
        hits: list[RetrievalHit] = []
        for scope in scopes:
            index = self._bm25.get(scope)
            if index is not None:
                hits.extend(index.search(query, top_k=top_k, filters=filters))
        hits.sort(key=lambda hit: hit.score, reverse=True)
        for rank, hit in enumerate(hits[:top_k], start=1):
            hit.rank = rank
        return hits[:top_k]

    def _dense_search(
        self,
        query_vector: np.ndarray | None,
        *,
        scopes: Sequence[ScopeKey],
        top_k: int,
        filters: dict[str, object] | None,
    ) -> list[RetrievalHit]:
        if query_vector is None:
            raise ValueError("query vector is required for dense retrieval")
        vector = np.asarray(query_vector, dtype=np.float32).reshape(1, -1)
        predicate = metadata_filter(filters)
        hits: list[RetrievalHit] = []
        for scope in scopes:
            index = self._dense.get(scope)
            if index is None or index.ntotal == 0:
                continue
            base_dimension = index.d
            if vector.shape[1] != base_dimension:
                raise ValueError(
                    f"query embedding dimension {vector.shape[1]} does not match index {base_dimension}"
                )
            requested = min(max(top_k * 4, top_k), index.ntotal)
            scores, ids = index.search(vector, requested)
            for score, chunk_id in zip(scores[0], ids[0]):
                if chunk_id < 0:
                    continue
                chunk = self._chunks[int(chunk_id)]
                if not predicate(chunk):
                    continue
                hits.append(
                    RetrievalHit(
                        chunk=chunk,
                        score=float(score),
                        retrieval_method="dense",
                    )
                )
        hits.sort(key=lambda hit: hit.score, reverse=True)
        for rank, hit in enumerate(hits[:top_k], start=1):
            hit.rank = rank
        return hits[:top_k]
