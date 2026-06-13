"""
Plain Text Loader — handles .txt, .md, and .csv files.

Strategy:
  - Split on double-newlines (blank lines) to find natural paragraph breaks.
  - Detect markdown headings (# H1, ## H2) as section_title.
  - Group paragraphs into chunks of ~MAX_CHARS_PER_PAGE to keep pages uniform.
"""
import logging
import re
from pathlib import Path
from typing import Optional

from .base import BaseLoader, LoadedPage

logger = logging.getLogger(__name__)

MAX_CHARS_PER_PAGE = 3000  # ~750 tokens per "page"
HEADING_PATTERN = re.compile(r"^#{1,3}\s+(.+)$", re.MULTILINE)


class TextLoader(BaseLoader):
    SUPPORTED_EXTENSIONS = [".txt", ".md", ".markdown", ".csv", ".text"]

    def __init__(self, chars_per_page: int = MAX_CHARS_PER_PAGE):
        self.chars_per_page = chars_per_page

    def load(self, file_path: str) -> list[LoadedPage]:
        """
        Load a plain-text file and split it into logical pages.

        Respects blank-line paragraph boundaries — never cuts a paragraph
        in the middle. Detects markdown headings for section_title.
        """
        path = self._validate_path(file_path)
        logger.info("Loading text file: %s", path.name)

        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            raise IOError(f"Cannot read {file_path}: {e}")

        # Split on blank lines to get natural paragraphs
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]

        pages: list[LoadedPage] = []
        page_index = 0
        current_chars = 0
        current_paragraphs: list[str] = []
        current_heading: Optional[str] = None

        def flush():
            nonlocal current_chars, page_index
            if not current_paragraphs:
                return
            text = "\n\n".join(current_paragraphs)
            page_index += 1
            pages.append(
                LoadedPage(
                    text=text,
                    page_number=page_index,
                    section_title=current_heading,
                    source_path=str(path),
                    extra={"source_format": path.suffix.lstrip(".")},
                )
            )
            current_paragraphs.clear()
            current_chars = 0

        for para in paragraphs:
            # Check if this paragraph is a markdown heading
            heading_match = HEADING_PATTERN.match(para)
            if heading_match:
                current_heading = heading_match.group(1).strip()
                # Don't add the heading as content — it becomes the title
                continue

            # If adding this paragraph would overflow the page, flush first
            if current_chars + len(para) > self.chars_per_page and current_paragraphs:
                flush()

            current_paragraphs.append(para)
            current_chars += len(para)

        flush()  # Write the last page

        logger.info("Loaded %d pages from %s", len(pages), path.name)
        return pages
