"""
Loaders package — re-exports for convenience.
"""
from .base import BaseLoader, LoadedPage
from .pdf_loader import PDFLoader
from .docx_loader import DOCXLoader
from .text_loader import TextLoader
from .loader_factory import LoaderFactory

__all__ = [
    "BaseLoader",
    "LoadedPage",
    "PDFLoader",
    "DOCXLoader",
    "TextLoader",
    "LoaderFactory",
]
