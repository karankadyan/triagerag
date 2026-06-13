"""
Recursive Chunker — token-aware splitting using LangChain's
RecursiveCharacterTextSplitter.

This is the PRIMARY chunker for Week 3 and the DEFAULT fallback
when Ollama embeddings are unavailable.

Why RecursiveCharacterTextSplitter?
  - Tries to split on paragraph breaks first (\n\n), then sentences (\n),
    then spaces. This preserves as much semantic context as possible.
  - "Recursive" means it tries multiple separators in order of preference.
  - Produces chunks with configurable overlap to avoid losing context at
    chunk boundaries (important for multi-sentence medical facts).

Default settings:
  - chunk_size   = 1200 characters (~300 tokens for English text)
  - chunk_overlap = 200 characters (~50 tokens overlap between adjacent chunks)
  
These values are tuned for llama3.2:3b's 8K context window:
  - You can fit ~20 chunks in a single context window for RAG
  - 300 tokens per chunk leaves plenty of room for the question + answer
"""
import logging
from typing import Optional

from ..loaders.base import LoadedPage
from .base import BaseChunker, ChunkResult

logger = logging.getLogger(__name__)

# Default chunk parameters — tuned for llama3.2:3b
DEFAULT_CHUNK_SIZE = 1200       # characters (~300 tokens)
DEFAULT_CHUNK_OVERLAP = 200     # characters (~50 tokens)

# Separator priority: prefer splitting at paragraph breaks > newlines > words
SEPARATORS = ["\n\n", "\n", ". ", "? ", "! ", ", ", " ", ""]


class RecursiveChunker(BaseChunker):
    """
    Splits each LoadedPage into overlapping chunks using LangChain's
    RecursiveCharacterTextSplitter.

    This chunker works entirely offline — no LLM or embedding calls needed.
    """

    def __init__(
        self,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
        min_words_per_chunk: int = 15,
    ):
        super().__init__(min_words_per_chunk=min_words_per_chunk)
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

        try:
            from langchain_text_splitters import RecursiveCharacterTextSplitter
            self._splitter = RecursiveCharacterTextSplitter(
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
                separators=SEPARATORS,
                length_function=len,
                is_separator_regex=False,
            )
            logger.debug(
                "RecursiveChunker ready (size=%d, overlap=%d)",
                chunk_size, chunk_overlap
            )
        except ImportError:
            raise ImportError(
                "langchain-text-splitters required: pip install langchain-text-splitters"
            )

    def chunk(self, pages: list[LoadedPage]) -> list[ChunkResult]:
        """
        Split all pages into overlapping text chunks.

        Each chunk inherits the page_number and section_title of its source page.
        """
        raw_chunks: list[ChunkResult] = []
        total_pages = len(pages)

        for page_idx, page in enumerate(pages):
            if page.is_empty():
                continue

            # Use clean_text() to collapse whitespace before splitting
            text = page.clean_text()
            splits = self._splitter.split_text(text)

            logger.debug(
                "Page %d/%d → %d chunks (page_num=%s)",
                page_idx + 1, total_pages, len(splits), page.page_number
            )

            for split_text in splits:
                raw_chunks.append(
                    ChunkResult(
                        content=split_text.strip(),
                        chunk_index=0,  # Will be reassigned by _filter_and_index
                        page_number=page.page_number,
                        section_title=page.section_title,
                        extra_metadata={
                            "source_path": page.source_path,
                            "chunk_size": self.chunk_size,
                            "chunk_overlap": self.chunk_overlap,
                            "chunker": "recursive",
                        },
                    )
                )

        result = self._filter_and_index(raw_chunks)

        logger.info(
            "RecursiveChunker: %d pages → %d chunks "
            "(avg ~%d tokens/chunk)",
            total_pages,
            len(result),
            sum(c.estimated_tokens for c in result) // max(1, len(result)),
        )
        return result

    def stats(self, chunks: list[ChunkResult]) -> dict:
        """Returns a summary dict for verification/debugging output."""
        if not chunks:
            return {"chunk_count": 0}

        tokens = [c.estimated_tokens for c in chunks]
        return {
            "chunk_count": len(chunks),
            "avg_token_length": sum(tokens) // len(tokens),
            "min_token_length": min(tokens),
            "max_token_length": max(tokens),
            "total_tokens": sum(tokens),
            "sample_chunks": [
                {
                    "index": c.chunk_index,
                    "page": c.page_number,
                    "section": c.section_title,
                    "tokens": c.estimated_tokens,
                    "preview": c.content[:120] + ("..." if len(c.content) > 120 else ""),
                }
                for c in chunks[:3]  # Show first 3 chunks
            ],
        }
