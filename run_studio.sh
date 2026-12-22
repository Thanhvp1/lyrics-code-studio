#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${PORT:-6868}"
HOST="${HOST:-127.0.0.1}"
if [[ ! -x "${SCRIPT_DIR}/.venv/bin/python" ]]; then
  bash "${SCRIPT_DIR}/setup.sh"
fi
echo "Starting Lyrics Code Studio V3 at http://${HOST}:${PORT}"
exec "${SCRIPT_DIR}/lcs" studio --host "${HOST}" --port "${PORT}" --auto-port
