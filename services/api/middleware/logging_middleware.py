"""
logging_middleware.py — Request-scoped structlog context with trace_id binding.

Week 17 (upgrade.md Issue 21 completion):

Every log line emitted during a request now carries the same trace_id, making
it possible to grep a single UUID and get the complete story of a request:

  $ grep "trace_id=abc123" /var/log/medical-rag/api.log
  → Shows every log line from safety_node → retriever → generator → audit_log

Design decisions:
  - trace_id is generated here (Middleware layer), not in the agent.
    This means even authentication failures get a trace_id, which is useful
    for debugging.
  - If the request already has an X-Trace-ID header (e.g., from a load
    balancer), we reuse that ID. This allows end-to-end tracing across services.
  - We use structlog's contextvars support so bound context propagates
    automatically to any logger in the same async task.
  - The trace_id is also returned in the X-Trace-ID response header so
    clients can include it in bug reports.
"""
import uuid
import time
import structlog
from structlog.contextvars import bind_contextvars, clear_contextvars
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

logger = structlog.get_logger(__name__)


class TracingMiddleware(BaseHTTPMiddleware):
    """
    ASGI middleware that:
      1. Generates or inherits a trace_id for every request
      2. Binds trace_id + doctor_id (if auth header present) to structlog context
      3. Adds X-Trace-ID header to every response
      4. Logs request start + completion with timing

    Install in main.py:
        app.add_middleware(TracingMiddleware)
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        # ── 1. Trace ID ────────────────────────────────────────────────────────
        # Honour incoming trace header from load balancers / upstream services
        trace_id = request.headers.get("X-Trace-ID") or str(uuid.uuid4())

        # ── 2. Bind structlog context (propagates to all loggers in this task) ─
        clear_contextvars()
        bind_contextvars(
            trace_id=trace_id,
            method=request.method,
            path=request.url.path,
        )

        # Bind doctor_id if present in X-Doctor-ID header (dev bypass)
        doctor_id = request.headers.get("X-Doctor-ID")
        if doctor_id:
            bind_contextvars(doctor_id=doctor_id)

        # ── 3. Process request ─────────────────────────────────────────────────
        t0 = time.monotonic()
        logger.info("request_start", client=request.client.host if request.client else "unknown")

        try:
            response = await call_next(request)
        except Exception as exc:
            logger.error("request_unhandled_error", error=str(exc), exc_info=True)
            raise
        finally:
            latency_ms = int((time.monotonic() - t0) * 1000)
            status = getattr(response, "status_code", 0)
            logger.info(
                "request_complete",
                status_code=status,
                latency_ms=latency_ms,
            )

        # ── 4. Return trace_id in response header ──────────────────────────────
        response.headers["X-Trace-ID"] = trace_id
        return response


def configure_structlog():
    """
    Configure structlog for JSON output with timestamps.

    Call once at app startup (in main.py lifespan).

    Output format:
        {"timestamp": "2026-07-15T14:23:01Z", "level": "info", "service": "api",
         "trace_id": "abc123", "doctor_id": "...", "event": "request_start", ...}
    """
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,        # Merge bound context
            structlog.processors.TimeStamper(fmt="iso"),    # ISO 8601 timestamp
            structlog.stdlib.add_log_level,                 # "level": "info"
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.UnicodeDecoder(),
            structlog.processors.JSONRenderer(),            # JSON output
        ],
        wrapper_class=structlog.BoundLogger,
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )
