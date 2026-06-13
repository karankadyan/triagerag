"""
Semantic Chunker — embedding-aware splitting using LangChain's SemanticChunker.

This is the PREMIUM chunker that produces better retrieval quality than
the recursive chunker by splitting at points of semantic shift rather than
at fixed character counts.

How it works:
  1. Split text into sentences.
  2. Embed each sentence using Ollama's nomic-embed-text model.
  3. Detect where the cosine similarity between adjacent sentences drops below
     a threshold — those breakpoints become chunk boundaries.
  4. Merge short adjacent chunks to reach a minimum size.

When to use:
  - Week 4+ when Ollama's nomic-embed-text model is available.
  - When retrieval quality matters more than indexing speed.

When NOT to use:
  - During CI/testing (no Ollama available).
  - For very short documents (< 5 sentences).
  - Fall back to RecursiveChunker if Ollama is unreachable.

Prerequisite:
  ollama pull nomic-embed-text
  (Run once — model is ~270MB)
"""
import logging
from typing import Optional

from ..loaders.base import LoadedPage
from .base import BaseChunker, ChunkResult

logger = logging.getLogger(__name__)

# SemanticChunker percentile threshold — higher = fewer, larger chunks
# 85th percentile: split at the top 15% most significant semantic shifts
DEFAULT_BREAKPOINT_PERCENTILE = 85
DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434"
DEFAULT_EMBED_MODEL = "nomic-embed-text"


class SemanticChunker(BaseChunker):
    """
    Embedding-aware chunker using LangChain's SemanticChunker.

    Requires Ollama running locally with the nomic-embed-text model.
    Gracefully falls back to RecursiveChunker if Ollama is unreachable.
    """

    def __init__(
        self,
        embed_model: str = DEFAULT_EMBED_MODEL,
        ollama_base_url: str = DEFAULT_OLLAMA_BASE_URL,
        breakpoint_percentile: int = DEFAULT_BREAKPOINT_PERCENTILE,
        min_words_per_chunk: int = 15,
        fallback_on_error: bool = True,
    ):
        super().__init__(min_words_per_chunk=min_words_per_chunk)
        self.embed_model = embed_model
        self.ollama_base_url = ollama_base_url
        self.breakpoint_percentile = breakpoint_percentile
        self.fallback_on_error = fallback_on_error
        self._splitter = None

    def _get_splitter(self):
        """Lazily initialise the SemanticChunker (avoids startup delay)."""
        if self._splitter is not None:
            return self._splitter

        try:
            from langchain_ollama import OllamaEmbeddings
            from langchain_experimental.text_splitter import SemanticChunker

            embeddings = OllamaEmbeddings(
                model=self.embed_model,
                base_url=self.ollama_base_url,
            )

            self._splitter = SemanticChunker(
                embeddings=embeddings,
                breakpoint_threshold_type="percentile",
                breakpoint_threshold_amount=self.breakpoint_percentile,
            )
            logger.info(
                "SemanticChunker ready (model=%s, percentile=%d)",
                self.embed_model, self.breakpoint_percentile
            )
            return self._splitter

        except Exception as e:
            logger.warning("SemanticChunker init failed: %s", e)
            return None

    def chunk(self, pages: list[LoadedPage]) -> list[ChunkResult]:
        """
        Split pages using semantic similarity breakpoints.

        Falls back to RecursiveChunker if Ollama is not reachable.
        """
        splitter = self._get_splitter()

        if splitter is None:
            if self.fallback_on_error:
                logger.warning(
                    "SemanticChunker unavailable — falling back to RecursiveChunker. "
                    "To use semantic chunking, run: ollama pull %s",
                    self.embed_model,
                )
                from .recursive_chunker import RecursiveChunker
                return RecursiveChunker(
                    min_words_per_chunk=self.min_words_per_chunk
                ).chunk(pages)
            else:
                raise RuntimeError(
                    f"Cannot initialise SemanticChunker. "
                    f"Is Ollama running at {self.ollama_base_url}? "
                    f"Have you pulled the model? (ollama pull {self.embed_model})"
                )

        raw_chunks: list[ChunkResult] = []

        for page in pages:
            if page.is_empty():
                continue

            text = page.clean_text()

            try:
                splits = splitter.split_text(text)
            except Exception as e:
                logger.warning(
                    "SemanticChunker failed on page %s: %s — skipping",
                    page.page_number, e
                )
                continue

            for split_text in splits:
                raw_chunks.append(
                    ChunkResult(
                        content=split_text.strip(),
                        chunk_index=0,
                        page_number=page.page_number,
                        section_title=page.section_title,
                        extra_metadata={
                            "source_path": page.source_path,
                            "embed_model": self.embed_model,
                            "breakpoint_percentile": self.breakpoint_percentile,
                            "chunker": "semantic",
                        },
                    )
                )

        result = self._filter_and_index(raw_chunks)

        logger.info(
            "SemanticChunker: %d pages → %d chunks",
            len(pages), len(result)
        )
        return result

    @staticmethod
    def check_ollama_available(
        base_url: str = DEFAULT_OLLAMA_BASE_URL,
        model: str = DEFAULT_EMBED_MODEL,
    ) -> tuple[bool, str]:
        """
        Utility: check if Ollama is running and the embed model is available.

        Returns:
            (True, "ok") if ready.
            (False, error_message) if not.
        """
        try:
            import httpx
            r = httpx.get(f"{base_url}/api/tags", timeout=3)
            if r.status_code != 200:
                return False, f"Ollama returned HTTP {r.status_code}"

            models = [m["name"] for m in r.json().get("models", [])]
            # Check both "nomic-embed-text" and "nomic-embed-text:latest"
            has_model = any(m.startswith(model) for m in models)
            if not has_model:
                return False, (
                    f"Model '{model}' not found in Ollama. "
                    f"Available: {models}. "
                    f"Fix: ollama pull {model}"
                )
            return True, "ok"
        except Exception as e:
            return False, f"Cannot reach Ollama at {base_url}: {e}"
