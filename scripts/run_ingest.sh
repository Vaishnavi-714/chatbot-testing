#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_ROOT"

if [ -f ".env" ]; then
    export $(grep -v '^#' .env | xargs)
fi

MODE="${1:-full}"
echo "[technoai] Starting ingestion pipeline (mode: $MODE)..."
python -m chatbot.ingestion.pipeline --mode "$MODE"
echo "[technoai] Ingestion complete."
