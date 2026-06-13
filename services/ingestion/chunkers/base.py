"""
Base types for the chunking layer.

ChunkResult is the final output of any chunker — it maps directly to the
fields of the `chunks` DB table in models/chunk.py.
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional

from ..loaders.base import LoadedPage


@dataclass
class ChunkResult:
    """
    A single chunk ready to be stored in the `chunks` table.

    Fields mirror the Chunk ORM model exactly so the ingestion pipeline
    can insert directly without field mapping.

    Attributes:
        content       — The chunk text shown to users in citations.
        context       — LLM-prepended context prepended to content for embedding.
                        If None, content is embedded as-is.
        chunk_index   — 0-based index within this document.
        page_number   — Source page (from LoadedPage.page_number).
        section_title — Nearest heading (from LoadedPage.section_title).
        estimated_tokens — Rough token count (char_count // 4).
        extra_metadata   — Any extra key-value data for debugging.
    """
    content: str
    chunk_index: int
    page_number: Optional[int] = None
    section_title: Optional[str] = None
    context: Optional[str] = None
    extra_metadata: dict = field(default_factory=dict)

    @property
    def estimated_tokens(self) -> int:
        return max(1, len(self.content) // 4)

    @property
    def word_count(self) -> int:
        return len(self.content.split())

    def is_valid(self, min_words: int = 10) -> bool:
        """Returns False for chunks that are too short to be useful."""
        return self.word_count >= min_words

    def embedding_text(self) -> str:
        """
        Returns the text to embed.
        If context is set (added by ContextTagger in Week 4),
        prepend it to content for a richer embedding signal.
        """
        if self.context:
            return f"{self.context}\n\n{self.content}"
        return self.content


class BaseChunker(ABC):
    """
    Abstract base class for all chunkers.

    A chunker receives a list of LoadedPages and returns a flat list of
    ChunkResults. The chunker is responsible for:
      - Splitting page text into appropriately-sized fragments
      - Preserving page_number and section_title from the source page
      - Assigning globally unique chunk_index across all pages
      - Filtering out chunks that are too short
    """

    def __init__(self, min_words_per_chunk: int = 15):
        self.min_words_per_chunk = min_words_per_chunk

    @abstractmethod
    def chunk(self, pages: list[LoadedPage]) -> list[ChunkResult]:
        """
        Split loaded pages into chunks.

        Args:
            pages: Output from any BaseLoader.

        Returns:
            list[ChunkResult] — ready to embed and store.
        """
        ...

    def _filter_and_index(self, chunks: list[ChunkResult]) -> list[ChunkResult]:
        """
        Filter out too-short chunks and reassign chunk_index sequentially.
        Called by concrete chunkers after splitting.
        """
        valid = [c for c in chunks if c.is_valid(self.min_words_per_chunk)]
        for i, chunk in enumerate(valid):
            chunk.chunk_index = i
        return valid
