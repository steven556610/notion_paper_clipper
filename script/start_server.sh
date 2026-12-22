#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_DIR"

HOST="${BRIDGE_HOST:-127.0.0.1}"
PORT="${BRIDGE_PORT:-8765}"

echo "[*] Starting Notion Paper Clipper Bridge at http://${HOST}:${PORT} ..."
exec /opt/miniconda3/envs/notion_paper_clipper/bin/uvicorn server.app:app \
  --host "$HOST" \
  --port "$PORT" \
  --reload
