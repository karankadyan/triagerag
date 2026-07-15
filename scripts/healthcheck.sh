#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# Medical RAG Platform — Health Check Script
# ─────────────────────────────────────────────────────────────────────────────
#
# Usage:
#   ./scripts/healthcheck.sh              # Check all services (prod compose)
#   ./scripts/healthcheck.sh dev          # Check dev services only
#
# Checks: API, Postgres, Redis (auth/cache/celery), Celery worker, Nginx
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

MODE="${1:-prod}"
API_URL="${API_URL:-http://localhost:8000}"
ADMIN_URL="${ADMIN_URL:-http://localhost:3001}"
PATIENT_URL="${PATIENT_URL:-http://localhost:3002}"

# ── Colours ────────────────────────────────────────────────────────────────────
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

PASS="${GREEN}✅ OK${NC}"
FAIL="${RED}❌ FAIL${NC}"
WARN="${YELLOW}⚠️  WARN${NC}"

check_http() {
  local name="$1" url="$2"
  if curl -sf --max-time 5 "$url" > /dev/null 2>&1; then
    echo -e "  $name: $PASS"
  else
    echo -e "  $name: $FAIL  ($url)"
  fi
}

check_redis() {
  local name="$1" host="$2" port="${3:-6379}"
  if redis-cli -h "$host" -p "$port" ping 2>/dev/null | grep -q PONG; then
    echo -e "  $name: $PASS"
  else
    echo -e "  $name: $FAIL  ($host:$port)"
  fi
}

check_postgres() {
  local name="$1" host="$2" port="${3:-5432}" user="${4:-medical_rag_user}" db="${5:-medical_rag}"
  if pg_isready -h "$host" -p "$port" -U "$user" -d "$db" -q 2>/dev/null; then
    echo -e "  $name: $PASS"
  else
    echo -e "  $name: $FAIL  ($host:$port/$db)"
  fi
}

check_docker_container() {
  local name="$1" container="$2"
  if docker inspect --format='{{.State.Health.Status}}' "$container" 2>/dev/null | grep -q "healthy"; then
    echo -e "  $name: $PASS"
  elif docker ps --format '{{.Names}}' 2>/dev/null | grep -q "^${container}$"; then
    echo -e "  $name: $WARN (running, no healthcheck)"
  else
    echo -e "  $name: $FAIL (not running)"
  fi
}

echo ""
echo -e "${CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo -e "${CYAN}  Medical RAG Platform — Health Check (${MODE})${NC}"
echo -e "${CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo ""

echo "  Applications:"
check_http "FastAPI /health" "${API_URL}/health"
check_http "Patient Portal  " "${PATIENT_URL}"
check_http "Admin Portal    " "${ADMIN_URL}"
echo ""

if [[ "$MODE" == "prod" ]]; then
  echo "  Containers:"
  check_docker_container "postgres       " "medical_rag_postgres"
  check_docker_container "pgbouncer      " "medical_rag_pgbouncer"
  check_docker_container "redis-auth     " "medical_rag_redis_auth"
  check_docker_container "redis-cache    " "medical_rag_redis_cache"
  check_docker_container "redis-celery   " "medical_rag_redis_celery"
  check_docker_container "api            " "medical_rag_api"
  check_docker_container "worker         " "medical_rag_worker"
  check_docker_container "nginx          " "medical_rag_nginx"
  echo ""
else
  echo "  Infrastructure (dev):"
  check_postgres "Postgres (direct)  " "localhost" "5432"
  check_redis    "Redis (all-in-one) " "localhost" "6379"
  echo ""
fi

echo -e "${CYAN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo ""
