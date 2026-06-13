"""
Context Tagger — enriches each chunk with a brief LLM-generated summary.

Based on Anthropic's "Contextual Retrieval" paper (2024).

The Problem:
  When you split a medical textbook into chunks, each chunk loses its context.
  e.g. "The recommended starting dose is 5mg once daily."
  → Without context, which drug? Which condition? Which patient group?
  → The embedding of this orphaned sentence scores poorly in retrieval.

The Solution:
  Use a fast LLM to generate 1–2 sentences of context for each chunk,
  describing its position and meaning within the full document.
  Prepend this context before embedding so the vector captures both
  the chunk's content AND its place in the document.

Result:
  Retrieval accuracy improves by ~49% (Anthropic paper, 2024).

Dev config: llama3.2:3b via Ollama (fast enough for local indexing)
Prod config: gemini-1.5-flash or gpt-4o-mini (cheaper, faster at scale)
"""
import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)


CONTEXT_PROMPT = """\
You are a medical document indexing assistant.

Here is the beginning of the document this chunk comes from:
<document_start>
{doc_preview}
</document_start>

Here is a specific chunk from that document:
<chunk>
{chunk_content}
</chunk>

Write 1–2 concise sentences that:
1. Situate this chunk within the overall document
2. Identify the key medical concept or clinical point it covers
3. Note any important patient population, drug, condition, or procedure mentioned

Respond with ONLY the context sentences. No preamble, no labels.
""".strip()

# Characters of the first page to use as document preview
DOC_PREVIEW_CHARS = 800


@dataclass
class TagResult:
    context: str
    chunk_index: int
    latency_ms: int
    skipped: bool = False


class ContextTagger:
    """
    Generates contextual summaries for each chunk using a local LLM.

    Usage:
        tagger = ContextTagger()
        tagged = await tagger.tag_chunks(chunks, pages)
    """

    def __init__(
        self,
        model: str = "llama3.2:3b",
        base_url: str = "http://localhost:11434",
        enabled: bool = True,
        max_context_tokens: int = 120,  # Keep contexts short for embedding efficiency
        timeout_seconds: int = 30,
    ):
        self.model = model
        self.base_url = base_url
        self.enabled = enabled
        self.max_context_tokens = max_context_tokens
        self.timeout_seconds = timeout_seconds
        self._llm = None

    def _get_llm(self):
        """Lazily initialise the Ollama LLM client."""
        if self._llm is not None:
            return self._llm
        try:
            from langchain_ollama import ChatOllama
            self._llm = ChatOllama(
                model=self.model,
                base_url=self.base_url,
                temperature=0.1,  # Low temperature: we want factual, consistent context
                num_predict=self.max_context_tokens,
            )
            logger.info("ContextTagger using model=%s at %s", self.model, self.base_url)
            return self._llm
        except Exception as e:
            logger.error("Cannot initialise ContextTagger LLM: %s", e)
            return None

    async def tag_chunk(
        self,
        chunk_content: str,
        chunk_index: int,
        doc_preview: str,
    ) -> TagResult:
        """
        Generate context for a single chunk.

        Returns TagResult with context="" and skipped=True on any error
        so the pipeline continues without failing.
        """
        if not self.enabled:
            return TagResult(context="", chunk_index=chunk_index, latency_ms=0, skipped=True)

        llm = self._get_llm()
        if llm is None:
            return TagResult(context="", chunk_index=chunk_index, latency_ms=0, skipped=True)

        prompt = CONTEXT_PROMPT.format(
            doc_preview=doc_preview[:DOC_PREVIEW_CHARS],
            chunk_content=chunk_content[:1500],  # Truncate very long chunks for the prompt
        )

        t0 = time.monotonic()
        try:
            # Use asyncio.to_thread since ChatOllama's invoke is synchronous
            response = await asyncio.wait_for(
                asyncio.to_thread(llm.invoke, prompt),
                timeout=self.timeout_seconds,
            )
            context = response.content.strip()
            latency_ms = int((time.monotonic() - t0) * 1000)
            logger.debug(
                "Tagged chunk %d in %dms: %s...",
                chunk_index, latency_ms, context[:60]
            )
            return TagResult(context=context, chunk_index=chunk_index, latency_ms=latency_ms)

        except asyncio.TimeoutError:
            logger.warning("Context tagging timed out for chunk %d", chunk_index)
            return TagResult(context="", chunk_index=chunk_index, latency_ms=self.timeout_seconds * 1000, skipped=True)
        except Exception as e:
            logger.warning("Context tagging failed for chunk %d: %s", chunk_index, e)
            return TagResult(context="", chunk_index=chunk_index, latency_ms=0, skipped=True)

    async def tag_chunks(
        self,
        chunk_contents: list[str],
        doc_preview: str,
        concurrency: int = 1,  # Sequential by default — safe for local Ollama
    ) -> list[TagResult]:
        """
        Tag all chunks in a document.

        Args:
            chunk_contents: List of raw chunk text strings.
            doc_preview:    First ~800 chars of the document (provides overall context).
            concurrency:    Parallel calls (keep at 1 for local Ollama to avoid OOM).

        Returns:
            list[TagResult] in the same order as chunk_contents.
        """
        total = len(chunk_contents)
        logger.info(
            "ContextTagger: tagging %d chunks with model=%s (concurrency=%d)",
            total, self.model, concurrency
        )

        results: list[Optional[TagResult]] = [None] * total

        # Process in batches for concurrency support (ready for cloud APIs in production)
        semaphore = asyncio.Semaphore(concurrency)

        async def tag_with_semaphore(content: str, idx: int) -> None:
            async with semaphore:
                results[idx] = await self.tag_chunk(content, idx, doc_preview)
                if (idx + 1) % 5 == 0 or idx == total - 1:
                    logger.info(
                        "Context tagging progress: %d/%d chunks done",
                        idx + 1, total
                    )

        await asyncio.gather(*[
            tag_with_semaphore(content, i)
            for i, content in enumerate(chunk_contents)
        ])

        return [r for r in results if r is not None]

    @staticmethod
    def build_doc_preview(pages) -> str:
        """
        Build a document preview from the first page of LoadedPage objects.
        Used as the 'document start' context in the tagging prompt.
        """
        if not pages:
            return ""
        first_page = pages[0]
        return first_page.text[:DOC_PREVIEW_CHARS]
