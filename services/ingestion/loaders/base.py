"""
Base types for the document loading layer.

LoadedPage is the single shared data structure between all loaders and chunkers.
Every loader returns list[LoadedPage], every chunker consumes list[LoadedPage].
"""
from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class LoadedPage:
    """
    A single page/section extracted from a source document.
    This is the contract between loaders and chunkers.

    Attributes:
        text         — Raw text content of this page/section.
        page_number  — 1-based page number (None for flat text files).
        section_title— Nearest heading detected above this text (optional).
        source_path  — Absolute path to the source file.
        extra        — Any loader-specific extra data (tables, footnotes, etc.).
    """
    text: str
    page_number: Optional[int] = None
    section_title: Optional[str] = None
    source_path: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def word_count(self) -> int:
        return len(self.text.split())

    @property
    def char_count(self) -> int:
        return len(self.text)

    @property
    def estimated_tokens(self) -> int:
        """Rough token estimate: 1 token ≈ 4 characters (works for English medical text)."""
        return max(1, self.char_count // 4)

    def is_empty(self) -> bool:
        return not self.text.strip()

    def clean_text(self) -> str:
        """Return text with collapsed whitespace — useful before chunking."""
        return re.sub(r"\s+", " ", self.text).strip()


class BaseLoader(ABC):
    """
    Abstract base class for all document loaders.

    Each concrete loader handles a specific file format (PDF, DOCX, TXT).
    They all return list[LoadedPage] so the chunking layer is format-agnostic.
    """

    SUPPORTED_EXTENSIONS: list[str] = []

    @abstractmethod
    def load(self, file_path: str) -> list[LoadedPage]:
        """
        Load a document and return a list of pages.

        Args:
            file_path: Absolute or relative path to the file.

        Returns:
            list[LoadedPage] — one element per page (PDF) or logical section (DOCX/TXT).

        Raises:
            FileNotFoundError: if the file does not exist.
            ValueError: if the file type is not supported by this loader.
        """
        ...

    @classmethod
    def supports(cls, file_path: str) -> bool:
        """Returns True if this loader can handle the given file's extension."""
        ext = Path(file_path).suffix.lower()
        return ext in cls.SUPPORTED_EXTENSIONS

    def _validate_path(self, file_path: str) -> Path:
        """Common path validation used by all loaders."""
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Document not found: {file_path}")
        if not path.is_file():
            raise ValueError(f"Path is not a file: {file_path}")
        return path
