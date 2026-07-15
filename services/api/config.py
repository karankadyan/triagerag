"""
Medical RAG Platform — Configuration
Reads all settings from environment variables via pydantic-settings.
Supports local Ollama development and production OpenAI/Gemini via env swap.

Week 16: Added production-grade settings:
  - Split Redis URLs (auth / cache / celery) so each can use different eviction policies
  - PgBouncer URL override (prod uses PgBouncer → Postgres; dev hits Postgres directly)
  - Domain + TLS settings for Nginx config
"""
from functools import lru_cache
from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── App ───────────────────────────────────────────────────────────────────
    app_name: str = "Medical RAG Platform"
    debug: bool = True
    api_version: str = "v1"

    # ── Database ──────────────────────────────────────────────────────────────
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "medical_rag"
    postgres_user: str = "karankadyan"  # admin/migration user (superuser)
    postgres_password: str = ""
    # App user: non-superuser so Postgres RLS policies are enforced (Week 13)
    postgres_app_user: str = "medical_app_user"
    postgres_app_password: str = "medical_app_dev_password_2024"

    # Week 16: PgBouncer connection pooler URL.
    # When set, the API uses this instead of direct Postgres.
    # Format: postgresql+asyncpg://user:pass@pgbouncer:5432/medical_rag
    # In prod docker-compose: PGBOUNCER_URL=postgresql+asyncpg://medical_rag_user:...@pgbouncer:5432/medical_rag
    pgbouncer_url: Optional[str] = None

    @property
    def database_url(self) -> str:
        """Admin URL (superuser) — used by Alembic migrations and management scripts."""
        pw = f":{self.postgres_password}" if self.postgres_password else ""
        return (
            f"postgresql+asyncpg://{self.postgres_user}{pw}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def app_database_url(self) -> str:
        """Application URL — via PgBouncer in prod, direct Postgres in dev.
        RLS is enforced on this connection (non-superuser).
        """
        if self.pgbouncer_url:
            return self.pgbouncer_url
        return (
            f"postgresql+asyncpg://{self.postgres_app_user}:{self.postgres_app_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    # ── Redis — Split by workload (Week 16) ──────────────────────────────────
    # Dev: all point to the same local Redis instance (different DBs).
    # Prod: each points to a dedicated Redis container with separate eviction policy.
    #
    #   redis-auth:   noeviction   — JWT tokens must NEVER be evicted
    #   redis-cache:  allkeys-lru  — semantic cache entries are safe to evict
    #   redis-celery: noeviction   — Celery task queue must not lose jobs
    redis_url: str = "redis://localhost:6379/0"   # legacy / session tokens
    redis_auth_url: str = "redis://localhost:6379/3"    # Week 16: auth-dedicated
    redis_cache_url: str = "redis://localhost:6379/0"   # Week 16: semantic cache
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    # ── LLM Provider ─────────────────────────────────────────────────────────
    # Switch between local Ollama (dev) and cloud APIs (prod) via env var.
    # local | openai | gemini
    llm_provider: str = "local"

    # ── Local Ollama Config (used when llm_provider=local) ───────────────────
    ollama_base_url: str = "http://localhost:11434"
    ollama_chat_model: str = "llama3.2:3b"
    ollama_embed_model: str = "nomic-embed-text"
    ollama_embed_dimension: int = 768  # nomic-embed-text produces 768-dim vectors

    # ── OpenAI Config (used when llm_provider=openai) ────────────────────────
    openai_api_key: str = ""
    openai_chat_model: str = "gpt-4o"
    openai_embed_model: str = "text-embedding-3-small"
    openai_embed_dimension: int = 1536

    # ── Gemini Config (used when llm_provider=gemini) ────────────────────────
    gemini_api_key: str = ""
    gemini_chat_model: str = "gemini-1.5-pro"

    # ── Storage ───────────────────────────────────────────────────────────────
    storage_backend: str = "local"  # local | s3
    local_storage_path: str = "./storage/documents"

    # ── Anonymous Session ─────────────────────────────────────────────────────
    anon_message_limit: int = 3
    anon_session_ttl_seconds: int = 86400  # 24 hours

    # ── Rate Limiting ─────────────────────────────────────────────────────────
    rate_limit_per_minute: int = 20
    token_budget_max: int = 8000

    # ── Auth / Security ────────────────────────────────────────────────────────
    # CHANGE in production — used to sign doctor JWT tokens
    jwt_secret: str = "dev-jwt-secret-change-in-prod-790db64592a506950c64f976376f3aeb"
    # CHANGE in production — used to sign anonymous session_id cookies
    anon_session_secret: str = "dev-anon-secret-change-in-prod-0c64f976376f3aeb2b16"

    # ── CORS ──────────────────────────────────────────────────────────────────
    cors_origins: list[str] = ["http://localhost:3001", "http://localhost:3002"]

    # ── Production / Nginx (Week 16) ──────────────────────────────────────────
    # Set DOMAIN in production .env, e.g. domain=medichat.example.com
    domain: str = "localhost"
    tls_cert_path: str = "/etc/letsencrypt/live/localhost/fullchain.pem"
    tls_key_path: str = "/etc/letsencrypt/live/localhost/privkey.pem"


@lru_cache
def get_settings() -> Settings:
    """Returns a cached Settings singleton. Import and call this everywhere."""
    return Settings()
