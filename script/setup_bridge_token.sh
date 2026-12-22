#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$PROJECT_DIR/.env"

if [[ ! -f "$ENV_FILE" ]]; then
  cp "$PROJECT_DIR/.env.example" "$ENV_FILE"
fi

TOKEN="$(openssl rand -hex 24)"

/opt/miniconda3/envs/notion_paper_clipper/bin/python - "$ENV_FILE" "$TOKEN" <<'PY'
import sys
from pathlib import Path

env_path = Path(sys.argv[1])
token = sys.argv[2]
lines = env_path.read_text(encoding="utf-8").splitlines()
replaced = False
out = []
for line in lines:
    if line.startswith("BRIDGE_API_KEY="):
        out.append(f"BRIDGE_API_KEY={token}")
        replaced = True
    else:
        out.append(line)
if not replaced:
    out.append(f"BRIDGE_API_KEY={token}")
env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
PY

chmod 600 "$ENV_FILE"

if command -v pbcopy >/dev/null 2>&1; then
  printf "%s" "$TOKEN" | pbcopy
  echo "[*] Generated a new 256-bit BRIDGE_API_KEY, saved to .env (chmod 600), and copied it to your macOS clipboard."
  echo "[*] Next: Open Notion Paper Clipper extension -> ⚙️ -> paste (Cmd+V) into X-Bridge-Token -> click 儲存並重新連線."
else
  echo "[*] Saved new BRIDGE_API_KEY to .env (chmod 600)."
fi

if [[ -x "$PROJECT_DIR/script/manage_launchd.sh" ]]; then
  "$PROJECT_DIR/script/manage_launchd.sh" restart || true
fi
