#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LABEL="com.notion_paper_clipper.bridge"
SRC_PLIST="$PROJECT_DIR/script/${LABEL}.plist"
DST_DIR="$HOME/Library/LaunchAgents"
DST_PLIST="$DST_DIR/${LABEL}.plist"
GUI_DOMAIN="gui/$(id -u)"

usage() {
  echo "Usage: $0 {install|uninstall|status|restart|logs}"
  exit 1
}

ACTION="${1:-}"
case "$ACTION" in
  install)
    mkdir -p "$DST_DIR" "$PROJECT_DIR/logs" "$PROJECT_DIR/data"
    cp "$SRC_PLIST" "$DST_PLIST"
    launchctl bootout "$GUI_DOMAIN/$LABEL" 2>/dev/null || true
    launchctl bootstrap "$GUI_DOMAIN" "$DST_PLIST"
    echo "[*] Installed and started $LABEL (KeepAlive on http://127.0.0.1:8765)."
    launchctl print "$GUI_DOMAIN/$LABEL" | grep -E "state =|pid =|path =" || true
    ;;
  uninstall)
    launchctl bootout "$GUI_DOMAIN/$LABEL" 2>/dev/null || true
    rm -f "$DST_PLIST"
    echo "[*] Uninstalled $LABEL."
    ;;
  status)
    if launchctl print "$GUI_DOMAIN/$LABEL" >/dev/null 2>&1; then
      echo "[*] $LABEL is loaded ($GUI_DOMAIN):"
      launchctl print "$GUI_DOMAIN/$LABEL" | grep -E "path =|state =|pid =|last exit code" || true
    else
      echo "[!] $LABEL is not loaded."
    fi
    ;;
  restart)
    launchctl kickstart -k "$GUI_DOMAIN/$LABEL"
    echo "[*] Restarted $LABEL."
    ;;
  logs)
    tail -n 50 "$PROJECT_DIR/logs/bridge_stdout.log" "$PROJECT_DIR/logs/bridge_stderr.log" 2>/dev/null || echo "No logs yet."
    ;;
  *)
    usage
    ;;
esac
