"""
Celery Application — configures the task queue backed by Redis.

Usage:
  # Start worker (from project root):
  cd services/api && source .venv/bin/activate
  celery -A celery_app worker --loglevel=info -Q ingestion

  # Monitor with Flower (optional):
  celery -A celery_app flower --port=5555
"""
import os
import sys
from celery import Celery

# Add api dir to path so tasks can import our modules
sys.path.insert(0, os.path.dirname(__file__))

from config import get_settings

settings = get_settings()

celery_app = Celery(
    "medical_rag",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["tasks.document_processing"],
)

celery_app.conf.update(
    # Serialization
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    # Timezone
    timezone="UTC",
    enable_utc=True,
    # Task routing — all heavy ingestion goes to the dedicated queue
    task_routes={
        "tasks.document_processing.process_document_task": {"queue": "ingestion"},
        "tasks.document_processing.reindex_document_task": {"queue": "ingestion"},
    },
    # Reliability
    task_acks_late=True,           # Ack only after completion (safe re-queue on crash)
    worker_prefetch_multiplier=1,  # One task at a time per worker (embedding is GPU-heavy)
    task_reject_on_worker_lost=True,
    # Result TTL
    result_expires=86400,  # Keep results 24h
    # Retry defaults
    task_max_retries=3,
    task_default_retry_delay=30,
)
