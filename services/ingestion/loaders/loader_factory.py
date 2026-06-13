"""
Loader Factory — picks the right loader based on file extension.

Usage:
    pages = LoaderFactory.load("my_document.pdf")
    pages = LoaderFactory.load("clinical_notes.docx")
    pages = LoaderFactory.load("guidelines.txt")

This is the only import the ingestion pipeline needs — the caller
never needs to know which specific loader was used.
"""
import logging
from pathlib import Path

from .base import BaseLoader, LoadedPage
from .pdf_loader import PDFLoader
from .docx_loader import DOCXLoader
from .text_loader import TextLoader

logger = logging.getLogger(__name__)

# Registry — ordered by priority (most specific first)
_LOADERS: list[type[BaseLoader]] = [
    PDFLoader,
    DOCXLoader,
    TextLoader,
]


class LoaderFactory:
    """
    Static factory that resolves the correct loader for a file
    and delegates loading to it.
    """

    @staticmethod
    def get_loader(file_path: str) -> BaseLoader:
        """
        Returns the appropriate loader instance for the given file.

        Raises:
            ValueError: if no registered loader supports the file extension.
        """
        ext = Path(file_path).suffix.lower()
        for loader_cls in _LOADERS:
            if loader_cls.supports(file_path):
                logger.debug("Using %s for extension %s", loader_cls.__name__, ext)
                return loader_cls()

        supported = [ext for cls in _LOADERS for ext in cls.SUPPORTED_EXTENSIONS]
        raise ValueError(
            f"Unsupported file type: '{ext}'. "
            f"Supported extensions: {sorted(set(supported))}"
        )

    @staticmethod
    def load(file_path: str) -> list[LoadedPage]:
        """
        Convenience method: resolve loader + load in one call.

        Args:
            file_path: Path to the document to load.

        Returns:
            list[LoadedPage] — ready for chunking.
        """
        loader = LoaderFactory.get_loader(file_path)
        return loader.load(file_path)

    @staticmethod
    def supported_extensions() -> list[str]:
        """Returns all extensions that can be loaded."""
        return sorted(
            {ext for cls in _LOADERS for ext in cls.SUPPORTED_EXTENSIONS}
        )
