from __future__ import annotations

import re
from collections.abc import Sequence

import numpy as np

from .config import Settings
from .domain import ChunkDraft, ParsedSection
from .providers import EmbeddingProvider


SENTENCE_BOUNDARY = re.compile(r"(?<=[。！？!?；;])\s*|(?<=\.)\s+")


def _group_pieces(pieces: Sequence[str], target_chars: int) -> list[str]:
    groups: list[str] = []
    current: list[str] = []
    current_size = 0
    for raw_piece in pieces:
        piece = raw_piece.strip()
        if not piece:
            continue
        if current and current_size + len(piece) > target_chars:
            groups.append("\n".join(current))
            current = []
            current_size = 0
        current.append(piece)
        current_size += len(piece)
    if current:
        groups.append("\n".join(current))
    return groups


def atomic_units(section: ParsedSection, target_chars: int = 420) -> list[str]:
    """Create semantic comparison units while preserving code/table structure."""

    text = section.text.strip()
    if not text:
        return []

    if section.kind == "table":
        return _group_pieces(text.splitlines(), target_chars)

    if section.kind == "code":
        blocks = re.split(r"\n\s*\n|(?=^\s*(?:class|def|function|interface)\s+)", text, flags=re.M)
        return _group_pieces(blocks, target_chars)

    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    units: list[str] = []
    for paragraph in paragraphs:
        if len(paragraph) <= target_chars:
            units.append(paragraph)
            continue
        sentences = SENTENCE_BOUNDARY.split(paragraph)
        if len(sentences) == 1:
            sentences = [
                paragraph[start : start + target_chars]
                for start in range(0, len(paragraph), target_chars)
            ]
        units.extend(_group_pieces(sentences, target_chars))
    return units


class SemanticChunker:
    """Split at low adjacent-unit semantic similarity with size guardrails."""

    def __init__(self, embedder: EmbeddingProvider, settings: Settings):
        self.embedder = embedder
        self.settings = settings

    def chunk_sections(self, sections: Sequence[ParsedSection]) -> list[ChunkDraft]:
        chunks: list[ChunkDraft] = []
        for section_index, section in enumerate(sections):
            section_chunks = self._chunk_section(section)
            for chunk_index, text in enumerate(section_chunks):
                metadata = {
                    **section.metadata,
                    "kind": section.kind,
                    "section_index": section_index,
                    "semantic_chunk_index": chunk_index,
                }
                chunks.append(
                    ChunkDraft(
                        text=text,
                        source=section.source,
                        metadata=metadata,
                    )
                )
        return chunks

    def _chunk_section(self, section: ParsedSection) -> list[str]:
        units = atomic_units(section)
        if not units:
            return []
        if len(units) == 1:
            return self._hard_split(units[0])

        vectors = self.embedder.embed(units)
        if vectors.shape[0] != len(units):
            raise ValueError("embedding provider returned an unexpected row count")

        similarities = np.sum(vectors[:-1] * vectors[1:], axis=1)
        cutoff = float(
            np.percentile(
                similarities,
                self.settings.semantic_breakpoint_percentile,
            )
        )
        break_after = {
            index for index, similarity in enumerate(similarities) if similarity <= cutoff
        }

        output: list[str] = []
        current: list[str] = []
        for index, unit in enumerate(units):
            prospective_size = len("\n\n".join([*current, unit]))
            if current and prospective_size > self.settings.semantic_max_chunk_chars:
                self._emit(output, current)
                current = current[-self.settings.semantic_overlap_units :] if self.settings.semantic_overlap_units else []

            current.append(unit)
            current_size = len("\n\n".join(current))
            if (
                index in break_after
                and current_size >= self.settings.semantic_min_chunk_chars
            ):
                self._emit(output, current)
                current = current[-self.settings.semantic_overlap_units :] if self.settings.semantic_overlap_units else []

        if current:
            tail = "\n\n".join(current).strip()
            if output and len(tail) < self.settings.semantic_min_chunk_chars:
                merged = f"{output[-1]}\n\n{tail}"
                if len(merged) <= int(self.settings.semantic_max_chunk_chars * 1.25):
                    output[-1] = merged
                elif tail != output[-1]:
                    output.append(tail)
            elif not output or tail != output[-1]:
                output.append(tail)

        final: list[str] = []
        for text in output:
            final.extend(self._hard_split(text))
        return final

    @staticmethod
    def _emit(output: list[str], units: Sequence[str]) -> None:
        text = "\n\n".join(units).strip()
        if text and (not output or text != output[-1]):
            output.append(text)

    def _hard_split(self, text: str) -> list[str]:
        maximum = self.settings.semantic_max_chunk_chars
        if len(text) <= maximum:
            return [text.strip()] if text.strip() else []
        overlap = min(maximum // 10, 120)
        step = maximum - overlap
        return [
            text[start : start + maximum].strip()
            for start in range(0, len(text), step)
            if text[start : start + maximum].strip()
        ]
