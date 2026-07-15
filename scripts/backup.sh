#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Medical RAG Platform — Database Backup Script
# ─────────────────────────────────────────────────────────────────────────────
#
# Usage:
#   ./scripts/backup.sh                    # Backup to ./backups/
#   ./scripts/backup.sh /path/to/backups   # Backup to custom directory
#   BACKUP_S3_BUCKET=my-bucket ./scripts/backup.sh  # + upload to S3
#
# Environment variables:
#   DATABASE_URL         — PostgreSQL connection string (required)
#   BACKUP_DIR           — Local backup directory (default: ./backups)
#   BACKUP_RETAIN_DAYS   — Days to retain local backups (default: 30)
#   BACKUP_S3_BUCKET     — S3 bucket name for remote upload (optional)
#   BACKUP_S3_PREFIX     — S3 key prefix (default: medical-rag-backups)
#
# Cron example (daily at 2am):
#   0 2 * * * /opt/medical-rag/scripts/backup.sh >> /var/log/medical-rag-backup.log 2>&1
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

# ── Config ─────────────────────────────────────────────────────────────────────
BACKUP_DIR="${1:-${BACKUP_DIR:-./backups}}"
RETAIN_DAYS="${BACKUP_RETAIN_DAYS:-30}"
S3_BUCKET="${BACKUP_S3_BUCKET:-}"
S3_PREFIX="${BACKUP_S3_PREFIX:-medical-rag-backups}"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
FILENAME="medical_rag_${TIMESTAMP}.sql.gz"
BACKUP_PATH="${BACKUP_DIR}/${FILENAME}"

# ── Colours ────────────────────────────────────────────────────────────────────
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
NC='\033[0m'

log_info()    { echo -e "${GREEN}[BACKUP]${NC} $*"; }
log_warning() { echo -e "${YELLOW}[BACKUP]${NC} $*"; }
log_error()   { echo -e "${RED}[BACKUP]${NC} $*" >&2; }

# ── Validate environment ────────────────────────────────────────────────────────
if [[ -z "${DATABASE_URL:-}" ]]; then
  # Try to read from .env
  if [[ -f .env ]]; then
    # Extract the raw psql URL (not asyncpg)
    DB_RAW=$(grep ^DATABASE_URL .env | cut -d= -f2- | tr -d '"' | sed 's|postgresql+asyncpg|postgresql|')
    if [[ -z "$DB_RAW" ]]; then
      # Reconstruct from parts
      POSTGRES_HOST=$(grep ^POSTGRES_HOST .env | cut -d= -f2-)
      POSTGRES_PORT=$(grep ^POSTGRES_PORT .env | cut -d= -f2-)
      POSTGRES_DB=$(grep ^POSTGRES_DB .env | cut -d= -f2-)
      POSTGRES_USER=$(grep ^POSTGRES_USER .env | cut -d= -f2-)
      POSTGRES_PASSWORD=$(grep ^POSTGRES_PASSWORD .env | cut -d= -f2-)
      DB_RAW="postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@${POSTGRES_HOST:-localhost}:${POSTGRES_PORT:-5432}/${POSTGRES_DB:-medical_rag}"
    fi
    export DATABASE_URL="$DB_RAW"
  else
    log_error "DATABASE_URL not set and no .env found. Aborting."
    exit 1
  fi
fi

# Strip asyncpg driver prefix if present (pg_dump uses plain postgresql://)
PGURL="${DATABASE_URL/postgresql+asyncpg/postgresql}"

# ── Check pg_dump is available ──────────────────────────────────────────────────
if ! command -v pg_dump &>/dev/null; then
  log_error "pg_dump not found. Install postgresql-client."
  exit 1
fi

# ── Create backup directory ─────────────────────────────────────────────────────
mkdir -p "$BACKUP_DIR"
log_info "Backup directory: $BACKUP_DIR"

# ── Run backup ──────────────────────────────────────────────────────────────────
log_info "Starting backup → ${FILENAME}"
START_TIME=$(date +%s)

if pg_dump "$PGURL" \
    --format=custom \
    --compress=9 \
    --verbose \
    --no-password \
    2>&1 | gzip > "$BACKUP_PATH"; then
  END_TIME=$(date +%s)
  SIZE=$(du -sh "$BACKUP_PATH" | cut -f1)
  DURATION=$((END_TIME - START_TIME))
  log_info "✅ Backup completed: ${FILENAME} (${SIZE}) in ${DURATION}s"
else
  log_error "pg_dump failed! Removing incomplete backup file."
  rm -f "$BACKUP_PATH"
  exit 1
fi

# ── Upload to S3 (optional) ─────────────────────────────────────────────────────
if [[ -n "$S3_BUCKET" ]]; then
  S3_PATH="s3://${S3_BUCKET}/${S3_PREFIX}/${FILENAME}"
  log_info "Uploading to ${S3_PATH}..."
  if command -v aws &>/dev/null; then
    aws s3 cp "$BACKUP_PATH" "$S3_PATH" --storage-class STANDARD_IA
    log_info "✅ Uploaded to S3: ${S3_PATH}"
  elif command -v rclone &>/dev/null; then
    rclone copy "$BACKUP_PATH" "${S3_BUCKET}:${S3_PREFIX}/"
    log_info "✅ Uploaded via rclone"
  else
    log_warning "S3 upload skipped — neither 'aws' nor 'rclone' found"
  fi
fi

# ── Prune old backups ───────────────────────────────────────────────────────────
log_info "Pruning backups older than ${RETAIN_DAYS} days..."
PRUNED=$(find "$BACKUP_DIR" -name "medical_rag_*.sql.gz" -mtime "+${RETAIN_DAYS}" -print -delete | wc -l)
log_info "Pruned ${PRUNED} old backup(s)"

# ── Summary ─────────────────────────────────────────────────────────────────────
REMAINING=$(find "$BACKUP_DIR" -name "medical_rag_*.sql.gz" | wc -l)
log_info "Backup complete. ${REMAINING} backup(s) retained in ${BACKUP_DIR}"
