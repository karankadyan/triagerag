"""
PDF Loader — extracts text page-by-page using pdfplumber.

Why pdfplumber over PyMuPDF or PyPDF2?
  - pdfplumber handles complex medical PDFs well (tables, multi-column layouts)
  - It preserves reading order better than PyPDF2
  - It provides bounding box info for future table extraction

Medical PDFs often have:
  - Multi-column layouts (handled by extract_text with layout=True)
  - Tables (extractable with extract_tables())
  - Footnotes and headers (filtered out below a y-threshold)
"""
import logging
import re
from pathlib import Path
from typing import Optional

from .base import BaseLoader, LoadedPage

logger = logging.getLogger(__name__)


class PDFLoader(BaseLoader):
    SUPPORTED_EXTENSIONS = [".pdf"]

    def __init__(
        self,
        min_page_chars: int = 50,  # Skip pages with less than this many chars (likely blank/image)
        extract_tables: bool = False,  # Set True to include table text (Week 4+)
    ):
        self.min_page_chars = min_page_chars
        self.extract_tables = extract_tables

    def load(self, file_path: str) -> list[LoadedPage]:
        """
        Extract text from each page of a PDF.

        Returns one LoadedPage per non-empty page.
        Page numbers are 1-based to match physical document pages.
        """
        try:
            import pdfplumber
        except ImportError:
            raise ImportError("pdfplumber required: pip install pdfplumber")

        path = self._validate_path(file_path)
        pages: list[LoadedPage] = []

        logger.info("Loading PDF: %s", path.name)

        with pdfplumber.open(str(path)) as pdf:
            total_pages = len(pdf.pages)
            logger.info("PDF has %d pages", total_pages)

            for page_num, page in enumerate(pdf.pages, start=1):
                try:
                    text = page.extract_text(layout=True) or ""

                    # Optionally append table content as structured text
                    if self.extract_tables:
                        tables = page.extract_tables()
                        for table in tables:
                            table_text = self._format_table(table)
                            if table_text:
                                text += f"\n\n[TABLE]\n{table_text}\n[/TABLE]"

                    text = self._clean_pdf_text(text)

                    if len(text) < self.min_page_chars:
                        logger.debug("Skipping page %d (too short: %d chars)", page_num, len(text))
                        continue

                    # Try to detect a section heading from the first line
                    section_title = self._detect_section_title(text)

                    pages.append(
                        LoadedPage(
                            text=text,
                            page_number=page_num,
                            section_title=section_title,
                            source_path=str(path),
                            extra={"total_pages": total_pages},
                        )
                    )

                except Exception as e:
                    logger.warning("Error extracting page %d: %s", page_num, e)
                    continue

        logger.info(
            "Loaded %d/%d pages from %s",
            len(pages), total_pages, path.name
        )
        return pages

    def _clean_pdf_text(self, text: str) -> str:
        """Remove common PDF artifacts from extracted text."""
        # Collapse multiple blank lines to one
        text = re.sub(r"\n{3,}", "\n\n", text)
        # Remove page headers/footers that are typically very short lines
        lines = text.split("\n")
        # Keep lines that aren't just page numbers (e.g. "- 42 -" or just "42")
        lines = [
            line for line in lines
            if not re.match(r"^\s*[-–—]?\s*\d+\s*[-–—]?\s*$", line)
        ]
        return "\n".join(lines).strip()

    def _detect_section_title(self, text: str) -> Optional[str]:
        """
        Heuristic: if the first non-empty line is short (< 80 chars) and
        ends without a period, treat it as a heading.
        """
        for line in text.split("\n"):
            line = line.strip()
            if not line:
                continue
            if len(line) < 80 and not line.endswith("."):
                return line
            break
        return None

    def _format_table(self, table: list) -> str:
        """Convert a pdfplumber table (list of lists) to readable text."""
        if not table:
            return ""
        rows = []
        for row in table:
            cells = [str(cell or "").strip() for cell in row]
            rows.append(" | ".join(cells))
        return "\n".join(rows)
