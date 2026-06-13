"""
Embedder — wraps OllamaEmbeddings (nomic-embed-text) for batch embedding.

Model: nomic-embed-text
  - 768-dimensional output (matches Chunk.embedding Vector(768))
  - Context window: 8192 tokens (very generous for our ~300-token chunks)
  - Optimised for retrieval tasks (unlike general-purpose models)
  - Apache 2.0 licence — safe for commercial use

Production swap:
  Change llm_provider=openai in .env and this class automatically
  switches to text-embedding-3-small (1536-dim, via OpenAI API).
  Note: changing embedding dimensions requires re-indexing all chunks.
"""
import logging
import time
from typing import Optional

logger = logging.getLogger(__name__)


class Embedder:
    """
    Produces embedding vectors for a list of text strings.

    Supports local Ollama (nomic-embed-text) in dev and
    OpenAI embeddings in production, selected by the llm_provider setting.
    """

    def __init__(
        self,
        provider: str = "local",            # "local" | "openai"
        ollama_model: str = "nomic-embed-text",
        ollama_base_url: str = "http://localhost:11434",
        openai_model: str = "text-embedding-3-small",
        openai_api_key: str = "",
        batch_size: int = 32,               # Chunks per Ollama call
    ):
        self.provider = provider
        self.ollama_model = ollama_model
        self.ollama_base_url = ollama_base_url
        self.openai_model = openai_model
        self.openai_api_key = openai_api_key
        self.batch_size = batch_size
        self._embed_fn = None

    def _get_embed_fn(self):
        """Lazily initialise the embedding function."""
        if self._embed_fn is not None:
            return self._embed_fn

        if self.provider == "local":
            try:
                from langchain_ollama import OllamaEmbeddings
                model = OllamaEmbeddings(
                    model=self.ollama_model,
                    base_url=self.ollama_base_url,
                )
                # Verify connectivity with a tiny test embed
                test = model.embed_query("test")
                if not test:
                    raise ValueError("embed_query returned empty result")
                logger.info(
                    "Embedder: Ollama model=%s, dim=%d, base_url=%s",
                    self.ollama_model, len(test), self.ollama_base_url
                )
                self._embed_fn = model
            except Exception as e:
                raise RuntimeError(
                    f"Cannot connect to Ollama for embeddings: {e}\n"
                    f"Is Ollama running at {self.ollama_base_url}? "
                    f"Have you run: ollama pull {self.ollama_model}"
                )

        elif self.provider == "openai":
            try:
                from langchain_openai import OpenAIEmbeddings
                model = OpenAIEmbeddings(
                    model=self.openai_model,
                    api_key=self.openai_api_key,
                )
                logger.info("Embedder: OpenAI model=%s", self.openai_model)
                self._embed_fn = model
            except ImportError:
                raise ImportError(
                    "langchain-openai required for OpenAI embeddings: "
                    "pip install langchain-openai"
                )
        else:
            raise ValueError(f"Unknown embedding provider: {self.provider!r}")

        return self._embed_fn

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """
        Embed a list of texts. Returns one vector per text.

        Processes in batches of self.batch_size to avoid memory pressure.
        Each vector has dimension = ollama_embed_dimension (768 for nomic-embed-text).

        Args:
            texts: List of strings to embed.

        Returns:
            List of float vectors (same length as input).
        """
        fn = self._get_embed_fn()
        if not texts:
            return []

        all_vectors: list[list[float]] = []
        t0 = time.monotonic()

        for i in range(0, len(texts), self.batch_size):
            batch = texts[i : i + self.batch_size]
            try:
                vectors = fn.embed_documents(batch)
                all_vectors.extend(vectors)
                logger.debug(
                    "Embedded batch %d-%d (%d texts, dim=%d)",
                    i, i + len(batch), len(batch),
                    len(vectors[0]) if vectors else 0,
                )
            except Exception as e:
                logger.error("Embedding batch %d-%d failed: %s", i, i + len(batch), e)
                raise

        elapsed_ms = int((time.monotonic() - t0) * 1000)
        logger.info(
            "Embedded %d texts in %dms (%.1f ms/text)",
            len(texts), elapsed_ms,
            elapsed_ms / max(1, len(texts)),
        )
        return all_vectors

    def embed_query(self, query: str) -> list[float]:
        """
        Embed a single query string for retrieval.

        Note: nomic-embed-text uses different internal optimisations
        for documents vs queries. Use this method for user questions.
        """
        fn = self._get_embed_fn()
        return fn.embed_query(query)

    @property
    def dimension(self) -> Optional[int]:
        """
        Returns the embedding dimension once the model is initialised.
        Returns None before the first embed call.
        """
        if self._embed_fn is None:
            return None
        try:
            test = self._embed_fn.embed_query("dimension check")
            return len(test)
        except Exception:
            return None

    @classmethod
    def from_settings(cls, settings) -> "Embedder":
        """
        Factory: build an Embedder from the app Settings object.

        Usage:
            from config import get_settings
            embedder = Embedder.from_settings(get_settings())
        """
        return cls(
            provider=settings.llm_provider,
            ollama_model=settings.ollama_embed_model,
            ollama_base_url=settings.ollama_base_url,
            openai_model=getattr(settings, "openai_embed_model", "text-embedding-3-small"),
            openai_api_key=getattr(settings, "openai_api_key", ""),
        )
