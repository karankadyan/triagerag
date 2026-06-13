"""
Generator — sends the built prompt to the local LLM and returns the answer.

Week 5: basic single-turn generation via Ollama's ChatOllama.
Week 7: this gets replaced by the LangGraph agent with self-correction.

Key features:
  - Streaming support (returns a generator for SSE in Week 12)
  - Token budget enforcement (never exceed LLM context window)
  - Structured response with metadata for the API response
"""
import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Optional, AsyncGenerator

logger = logging.getLogger(__name__)

MAX_OUTPUT_TOKENS = 1024  # ~750 words — sufficient for clinical answers


@dataclass
class GeneratedAnswer:
    """The LLM's answer along with generation metadata."""
    answer: str
    model: str
    prompt_tokens_estimate: int
    output_tokens_estimate: int
    latency_ms: int
    chunks_cited: int
    had_context: bool


class Generator:
    """
    Sends a built prompt to the local Ollama LLM and returns the generated answer.

    Dev: llama3.2:3b via Ollama
    Prod: gpt-4o or gemini-1.5-pro (swap via llm_provider setting)
    """

    def __init__(
        self,
        model: str = "llama3.2:3b",
        base_url: str = "http://localhost:11434",
        temperature: float = 0.1,   # Low temperature for factual medical answers
        max_tokens: int = MAX_OUTPUT_TOKENS,
        timeout_seconds: int = 60,
    ):
        self.model = model
        self.base_url = base_url
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout_seconds = timeout_seconds
        self._llm = None

    def _get_llm(self):
        if self._llm is not None:
            return self._llm
        try:
            from langchain_ollama import ChatOllama
            self._llm = ChatOllama(
                model=self.model,
                base_url=self.base_url,
                temperature=self.temperature,
                num_predict=self.max_tokens,
            )
            logger.info("Generator using model=%s", self.model)
            return self._llm
        except ImportError:
            raise ImportError("langchain-ollama required: pip install langchain-ollama")

    async def generate(
        self,
        system_prompt: str,
        user_prompt: str,
        chunks_used: int = 0,
        had_context: bool = True,
    ) -> GeneratedAnswer:
        """
        Generate an answer given a system + user prompt pair.

        Runs the synchronous ChatOllama.invoke in a thread pool to avoid
        blocking the FastAPI event loop.

        Args:
            system_prompt: The grounding/role instructions.
            user_prompt:   The question + retrieved chunks.
            chunks_used:   Number of chunks included (for metadata).
            had_context:   Whether any context was available.

        Returns:
            GeneratedAnswer with the LLM's response text and metadata.
        """
        llm = self._get_llm()

        from langchain_core.messages import HumanMessage, SystemMessage
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ]

        t0 = time.monotonic()
        try:
            response = await asyncio.wait_for(
                asyncio.to_thread(llm.invoke, messages),
                timeout=self.timeout_seconds,
            )
            answer = response.content.strip()
            latency_ms = int((time.monotonic() - t0) * 1000)

            logger.info(
                "Generated answer: model=%s latency=%dms len=%d",
                self.model, latency_ms, len(answer)
            )

            return GeneratedAnswer(
                answer=answer,
                model=self.model,
                prompt_tokens_estimate=(len(system_prompt) + len(user_prompt)) // 4,
                output_tokens_estimate=len(answer) // 4,
                latency_ms=latency_ms,
                chunks_cited=chunks_used,
                had_context=had_context,
            )

        except asyncio.TimeoutError:
            logger.error("LLM generation timed out after %ds", self.timeout_seconds)
            raise TimeoutError(
                f"LLM generation timed out after {self.timeout_seconds}s. "
                "Consider using a smaller model or reducing context size."
            )
        except Exception as e:
            logger.error("LLM generation failed: %s", e)
            raise

    @classmethod
    def from_settings(cls, settings) -> "Generator":
        """Build a Generator from the app Settings object."""
        return cls(
            model=settings.ollama_chat_model,
            base_url=settings.ollama_base_url,
        )
