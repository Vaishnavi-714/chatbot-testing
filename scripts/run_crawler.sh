#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_ROOT"

if [ -f ".env" ]; then
    export $(grep -v '^#' .env | xargs)
fi

echo "[technoai] Starting crawler..."
python -m crawler.main "$@"
echo "[technoai] Crawl complete."
