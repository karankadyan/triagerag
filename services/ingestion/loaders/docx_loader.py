"""
DOCX Loader — extracts text from Word documents using python-docx.

Medical Word documents often have:
  - Heading styles (Heading 1, Heading 2, ...) → used as section_title
  - Tables → formatted as structured text
  - Numbered/bulleted lists → preserved as-is

Strategy: iterate paragraphs and tables in document order,
group them into logical sections based on Heading styles.
"""
import logging
import re
from pathlib import Path
from typing import Optional

from .base import BaseLoader, LoadedPage

logger = logging.getLogger(__name__)

# Heading style names that mark a new section in the document
HEADING_STYLES = {
    "Heading 1", "Heading 2", "Heading 3",
    "heading 1", "heading 2", "heading 3",
    "Title", "Subtitle",
}
MIN_SECTION_WORDS = 20  # Sections shorter than this are merged into next


class DOCXLoader(BaseLoader):
    SUPPORTED_EXTENSIONS = [".docx", ".doc"]

    def load(self, file_path: str) -> list[LoadedPage]:
        """
        Extract text from a DOCX file, grouping by heading sections.
        Returns one LoadedPage per heading section.
        """
        try:
            from docx import Document
            from docx.oxml.ns import qn
        except ImportError:
            raise ImportError("python-docx required: pip install python-docx")

        path = self._validate_path(file_path)
        logger.info("Loading DOCX: %s", path.name)

        doc = Document(str(path))
        pages: list[LoadedPage] = []

        current_heading: Optional[str] = None
        current_lines: list[str] = []
        section_index = 0

        def flush_section():
            nonlocal current_lines, section_index
            text = "\n".join(line for line in current_lines if line.strip())
            if len(text.split()) >= MIN_SECTION_WORDS:
                section_index += 1
                pages.append(
                    LoadedPage(
                        text=text,
                        page_number=section_index,  # "page" = section for DOCX
                        section_title=current_heading,
                        source_path=str(path),
                        extra={"source_format": "docx"},
                    )
                )
            current_lines.clear()

        # Iterate document body elements in order (paragraphs and tables)
        for block in doc.element.body:
            tag = block.tag.split("}")[-1]  # Strip namespace

            if tag == "p":  # Paragraph
                para = _element_to_para(doc, block)
                if para is None:
                    continue

                style_name = para.style.name if para.style else ""
                text = para.text.strip()

                if not text:
                    continue

                if style_name in HEADING_STYLES:
                    # Flush current section, start new one
                    flush_section()
                    current_heading = text
                else:
                    current_lines.append(text)

            elif tag == "tbl":  # Table
                table_text = self._extract_table(doc, block)
                if table_text:
                    current_lines.append(f"\n[TABLE]\n{table_text}\n[/TABLE]\n")

        flush_section()  # Flush the last section

        if not pages:
            # Fallback: no headings found — return whole doc as one page
            all_text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
            if all_text.strip():
                pages.append(
                    LoadedPage(
                        text=all_text,
                        page_number=1,
                        section_title=None,
                        source_path=str(path),
                    )
                )

        logger.info("Loaded %d sections from %s", len(pages), path.name)
        return pages

    def _extract_table(self, doc, table_element) -> str:
        """Convert a DOCX table element to pipe-delimited text."""
        from docx.table import Table
        from docx.oxml import OxmlElement
        try:
            table = Table(table_element, doc)
            rows = []
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                rows.append(" | ".join(cells))
            return "\n".join(rows)
        except Exception:
            return ""


def _element_to_para(doc, element):
    """Convert an XML element to a docx Paragraph object."""
    from docx.text.paragraph import Paragraph
    try:
        return Paragraph(element, doc)
    except Exception:
        return None
