#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Medical RAG Platform — Database Restore Script
# ─────────────────────────────────────────────────────────────────────────────
#
# Usage:
#   ./scripts/restore.sh ./backups/medical_rag_20260714_020000.sql.gz
#
# WARNING: This DROPS and RECREATES the medical_rag database.
#          All data will be REPLACED by the backup contents.
#          Only run this in a controlled maintenance window.
#
# Prerequisites:
#   - DATABASE_URL or POSTGRES_* vars set (see .env)
#   - pg_restore and psql available
#   - Database server must be accessible
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

# ── Colours ────────────────────────────────────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

log_info()    { echo -e "${GREEN}[RESTORE]${NC} $*"; }
log_warning() { echo -e "${YELLOW}[RESTORE]${NC} $*"; }
log_error()   { echo -e "${RED}[RESTORE]${NC} $*" >&2; }

# ── Validate argument ───────────────────────────────────────────────────────────
BACKUP_FILE="${1:-}"
if [[ -z "$BACKUP_FILE" ]]; then
  echo "Usage: $0 <backup_file.sql.gz>"
  echo ""
  echo "Available backups:"
  ls -lah ./backups/medical_rag_*.sql.gz 2>/dev/null || echo "  (none found in ./backups/)"
  exit 1
fi

if [[ ! -f "$BACKUP_FILE" ]]; then
  log_error "Backup file not found: ${BACKUP_FILE}"
  exit 1
fi

# ── Safety confirmation ─────────────────────────────────────────────────────────
echo ""
log_warning "⚠️  DESTRUCTIVE OPERATION ⚠️"
echo ""
echo "  Backup file : $BACKUP_FILE"
echo "  File size   : $(du -sh "$BACKUP_FILE" | cut -f1)"
echo ""
echo "  This will DROP and RECREATE the medical_rag database."
echo "  All existing data will be PERMANENTLY REPLACED."
echo ""
read -r -p "Type 'yes I understand' to proceed: " CONFIRM
if [[ "$CONFIRM" != "yes I understand" ]]; then
  log_info "Restore cancelled."
  exit 0
fi

# ── Build connection string ─────────────────────────────────────────────────────
if [[ -z "${DATABASE_URL:-}" ]] && [[ -f .env ]]; then
  POSTGRES_HOST=$(grep ^POSTGRES_HOST .env | cut -d= -f2-)
  POSTGRES_PORT=$(grep ^POSTGRES_PORT .env | cut -d= -f2-)
  POSTGRES_DB=$(grep ^POSTGRES_DB .env | cut -d= -f2-)
  POSTGRES_USER=$(grep ^POSTGRES_USER .env | cut -d= -f2-)
  POSTGRES_PASSWORD=$(grep ^POSTGRES_PASSWORD .env | cut -d= -f2-)
fi

PGHOST="${POSTGRES_HOST:-localhost}"
PGPORT="${POSTGRES_PORT:-5432}"
PGDB="${POSTGRES_DB:-medical_rag}"
PGUSER="${POSTGRES_USER:-medical_rag_user}"
export PGPASSWORD="${POSTGRES_PASSWORD:-}"

# ── Drop and recreate database ──────────────────────────────────────────────────
log_info "Dropping and recreating database '${PGDB}'..."

psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d postgres <<SQL
SELECT pg_terminate_backend(pid)
FROM pg_stat_activity
WHERE datname = '${PGDB}' AND pid <> pg_backend_pid();
SQL

psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d postgres -c "DROP DATABASE IF EXISTS ${PGDB};"
psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d postgres -c "CREATE DATABASE ${PGDB};"

# ── Ensure extensions ───────────────────────────────────────────────────────────
psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDB" -c "CREATE EXTENSION IF NOT EXISTS vector;"
psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDB" -c "CREATE EXTENSION IF NOT EXISTS pg_trgm;"

# ── Restore ─────────────────────────────────────────────────────────────────────
log_info "Restoring from ${BACKUP_FILE}..."
START_TIME=$(date +%s)

gunzip -c "$BACKUP_FILE" | pg_restore \
    --host="$PGHOST" \
    --port="$PGPORT" \
    --username="$PGUSER" \
    --dbname="$PGDB" \
    --no-password \
    --verbose \
    --exit-on-error

END_TIME=$(date +%s)
DURATION=$((END_TIME - START_TIME))
log_info "✅ Restore completed in ${DURATION}s"

# ── Run any pending migrations ──────────────────────────────────────────────────
log_info "Running pending Alembic migrations..."
cd services/api
.venv/bin/alembic upgrade head
log_info "✅ Migrations applied"

echo ""
log_info "🎉 Restore complete. Database '${PGDB}' is live."
