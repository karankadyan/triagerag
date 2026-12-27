#!/bin/bash

# ─────────────────────────────────────────────────────────────────────────────
# Medical RAG Platform — Unified Start Script (Local Development)
# Boots the database, cache, backend server, celery worker, and frontend apps.
# Clean shutdown on Ctrl+C.
# ─────────────────────────────────────────────────────────────────────────────

# Color definitions
CYAN='\033[0;36m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

echo -e "${CYAN}======================================================"
echo -e "       Medical RAG Platform — Developer Bootloader"
echo -e "======================================================${NC}"

# 1. Environment Check
if [ ! -f .env ]; then
  echo -e "${YELLOW}[!] .env file not found. Copying .env.example...${NC}"
  cp .env.example .env
  echo -e "${GREEN}[✓] Created .env with default dev settings.${NC}"
fi

# 2. Check for Docker
if ! docker info >/dev/null 2>&1; then
  echo -e "${RED}[error] Docker is not running. Please start Docker Desktop first.${NC}"
  exit 1
fi

# 3. Boot Database and Cache
echo -e "\n${CYAN}[1/5] Booting PostgreSQL & Redis containers...${NC}"
docker compose up -d
if [ $? -ne 0 ]; then
  echo -e "${RED}[error] Failed to start Docker services.${NC}"
  exit 1
fi

# Wait for DB to be healthy
echo -e "${GREEN}Waiting for PostgreSQL to accept connections...${NC}"
until docker exec medical_rag_postgres pg_isready -U medical_rag_user -d medical_rag >/dev/null 2>&1; do
  sleep 1
done
echo -e "${GREEN}[✓] PostgreSQL is ready.${NC}"

# 4. Check & Install Python Virtual Environment
echo -e "\n${CYAN}[2/5] Checking backend dependencies...${NC}"
if [ ! -d services/api/.venv ]; then
  echo -e "${YELLOW}[!] Python virtual environment not found. Creating it...${NC}"
  cd services/api
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
  cd ../..
  echo -e "${GREEN}[✓] Virtual environment created and packages installed.${NC}"
else
  echo -e "${GREEN}[✓] Virtual environment found.${NC}"
fi

# 5. Apply Database Migrations
echo -e "\n${CYAN}[3/5] Applying Alembic database migrations...${NC}"
cd services/api
.venv/bin/alembic upgrade head
if [ $? -ne 0 ]; then
  echo -e "${RED}[error] Database migrations failed to apply.${NC}"
  cd ../..
  exit 1
fi
cd ../..
echo -e "${GREEN}[✓] Database schema is up to date.${NC}"

# 6. Check & Install Node Dependencies
echo -e "\n${CYAN}[4/5] Checking frontend dependencies...${NC}"
if [ ! -d node_modules ] || [ ! -d apps/patient/node_modules ]; then
  echo -e "${YELLOW}[!] node_modules not found. Installing workspace dependencies with pnpm...${NC}"
  if ! command -v pnpm &> /dev/null; then
    echo -e "${YELLOW}pnpm not found. Falling back to npm install...${NC}"
    npm install
  else
    pnpm install
  fi
  echo -e "${GREEN}[✓] Workspace dependencies installed.${NC}"
else
  echo -e "${GREEN}[✓] Frontend dependencies are installed.${NC}"
fi

# 7. Spin up services concurrently
echo -e "\n${CYAN}[5/5] Launching all services concurrently...${NC}"

# Array to keep track of spawned process PIDs
PIDS=()

# Cleanup handler on exit (Ctrl+C / SIGINT / SIGTERM)
cleanup() {
  echo -e "\n\n${YELLOW}======================================================"
  echo -e "       Shutting down Medical RAG Platform...          "
  echo -e "======================================================${NC}"
  
  # Terminate backend, worker, and frontend dev servers
  for pid in "${PIDS[@]}"; do
    if kill -0 "$pid" 2>/dev/null; then
      echo -e "Terminating process $pid..."
      kill -9 "$pid" 2>/dev/null
    fi
  done
  
  # Optional: stop docker containers
  echo -e "Stopping Docker containers..."
  docker compose down
  
  echo -e "${GREEN}[✓] Done. Goodbye!${NC}"
  exit 0
}

# Register the cleanup function
trap cleanup SIGINT SIGTERM EXIT

# Start API Server
echo -e "${CYAN}[API] Starting FastAPI server on http://localhost:8000...${NC}"
cd services/api
.venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000 > ../../api.log 2>&1 &
PIDS+=($!)
cd ../..

# Start Celery Worker
echo -e "${CYAN}[Celery] Starting background worker...${NC}"
cd services/api
.venv/bin/celery -A celery_app worker --loglevel=info > ../../celery.log 2>&1 &
PIDS+=($!)
cd ../..

# Start Frontend Portals (Patient, Admin, Widget)
echo -e "${CYAN}[Frontends] Starting Turborepo dev servers (Patient: 3002, Admin: 3001, Widget: 5173)...${NC}"
if command -v pnpm &> /dev/null; then
  pnpm dev &
  PIDS+=($!)
else
  npm run dev &
  PIDS+=($!)
fi

echo -e "\n${GREEN}======================================================"
echo -e "🚀 MEDICAL RAG PLATFORM IS ONLINE!"
echo -e "   - Patient Portal:   http://localhost:3002"
echo -e "   - Admin Portal:     http://localhost:3001"
echo -e "   - Widget Playground: http://localhost:5173"
echo -e "   - API Docs:         http://localhost:8000/docs"
echo -e "======================================================${NC}"
echo -e "${YELLOW}Logs are active. Press Ctrl+C to stop all services.${NC}\n"

# Keep the script running to tail logs / wait
wait
