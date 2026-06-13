"""
Ingestion package — Week 3 onwards.
Exposes the public interface for the document processing pipeline.
"""
from .loaders.loader_factory import LoaderFactory
from .loaders.base import LoadedPage
from .chunkers.recursive_chunker import RecursiveChunker
from .chunkers.semantic_chunker import SemanticChunker
from .chunkers.base import ChunkResult
from .embedder import Embedder
from .context_tagger import ContextTagger
from .pipeline import IngestionPipeline, PipelineConfig, PipelineResult

__all__ = [
    "LoaderFactory",
    "LoadedPage",
    "RecursiveChunker",
    "SemanticChunker",
    "ChunkResult",
    "Embedder",
    "ContextTagger",
    "IngestionPipeline",
    "PipelineConfig",
    "PipelineResult",
]

