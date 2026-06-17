#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_ROOT"

if [ -f ".env" ]; then
    export $(grep -v '^#' .env | xargs)
fi

PORT="${API_PORT:-8000}"
WORKERS="${WORKERS:-1}"
ENV="${APP_ENVIRONMENT:-development}"

echo "[technoai] Starting FastAPI server on port $PORT (env: $ENV)..."

if [ "$ENV" = "production" ]; then
    uvicorn chatbot.main:app \
        --host 0.0.0.0 \
        --port "$PORT" \
        --workers "$WORKERS" \
        --access-log
else
    uvicorn chatbot.main:app \
        --host 0.0.0.0 \
        --port "$PORT" \
        --reload \
        --log-level info
fi
