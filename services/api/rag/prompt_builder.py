"""
Prompt Builder — constructs the system + user prompt for the RAG answer.

Medical RAG prompts must be extremely precise:
  - Ground the answer strictly in the provided chunks
  - Never hallucinate — if the answer isn't in the chunks, say so
  - Include citations for every factual claim
  - Respect the doctor's custom disclaimer

The system prompt is doctor-specific (loaded from DB in Week 10+).
For now, a sensible default is used.
"""
from dataclasses import dataclass
from typing import Optional

from rag.retriever import RetrievedChunk


# Maximum characters of chunk content to include in the prompt
# At ~4 chars/token, 4000 chars ≈ 1000 tokens — leaves plenty for the answer
MAX_CHUNK_CHARS = 4000
MAX_CHUNKS_IN_PROMPT = 5


SYSTEM_PROMPT_TEMPLATE = """\
You are a medical information assistant for a licensed medical professional.

Your role:
- Answer clinical questions based ONLY on the provided reference documents.
- Be precise, factual, and cite your sources.
- If the answer is not found in the provided references, clearly state:
  "I don't have information about this in the current knowledge base."
- Never diagnose, prescribe, or replace professional clinical judgment.
- Keep responses concise and clinically structured.

{disclaimer}
""".strip()

USER_PROMPT_TEMPLATE = """\
## Question
{query}

## Reference Documents
{chunks_block}

## Instructions
Answer the question above based on the reference documents.
For each factual claim, cite the source using the format [Source: filename, page X].
If multiple sources support the same point, cite all of them.
End your response with a "## Sources" section listing all documents referenced.
""".strip()

NO_RESULTS_PROMPT = """\
## Question
{query}

## Note
No relevant information was found in the knowledge base for this question.

Please tell the user that this question falls outside the currently indexed documents,
and suggest they consult standard clinical references or contact a specialist.
""".strip()


@dataclass
class BuiltPrompt:
    """The complete prompt ready to send to the LLM."""
    system: str
    user: str
    chunks_used: int
    total_chars: int
    has_context: bool


def build_prompt(
    query: str,
    chunks: list[RetrievedChunk],
    disclaimer: Optional[str] = None,
    max_chunks: int = MAX_CHUNKS_IN_PROMPT,
) -> BuiltPrompt:
    """
    Build the system + user prompt for the RAG answer.

    Args:
        query:      The user's question.
        chunks:     Retrieved chunks (sorted by similarity, best first).
        disclaimer: Doctor-specific disclaimer appended to system prompt.
        max_chunks: Cap on how many chunks to include (to fit LLM context).

    Returns:
        BuiltPrompt with system and user strings ready to send.
    """
    # Format the disclaimer block
    disclaimer_block = ""
    if disclaimer:
        disclaimer_block = f"\n\nImportant disclaimer: {disclaimer}"

    system = SYSTEM_PROMPT_TEMPLATE.format(disclaimer=disclaimer_block)

    # No results case
    if not chunks:
        user = NO_RESULTS_PROMPT.format(query=query)
        return BuiltPrompt(
            system=system,
            user=user,
            chunks_used=0,
            total_chars=len(system) + len(user),
            has_context=False,
        )

    # Build chunks block — cap by max_chunks and character budget
    selected = chunks[:max_chunks]
    chunks_parts = []
    char_budget = MAX_CHUNK_CHARS

    for i, chunk in enumerate(selected, start=1):
        text = chunk.full_text()
        if len(text) > char_budget:
            text = text[:char_budget] + "..."
            chunks_parts.append(
                f"### Source {i}: {chunk.citation()}\n{text}"
            )
            break
        chunks_parts.append(
            f"### Source {i}: {chunk.citation()}\n{text}"
        )
        char_budget -= len(text)
        if char_budget <= 0:
            break

    chunks_block = "\n\n".join(chunks_parts)
    user = USER_PROMPT_TEMPLATE.format(query=query, chunks_block=chunks_block)

    return BuiltPrompt(
        system=system,
        user=user,
        chunks_used=len(chunks_parts),
        total_chars=len(system) + len(user),
        has_context=True,
    )
