#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${SCRIPT_DIR}"

echo "================================================================"
echo "  LYRICS CODE STUDIO V3 (SEEK2MP4 + ANTI-FLASH QA) — macOS"
echo "================================================================"
echo ""

if [[ ! -x ".venv/bin/python" ]] || [[ ! -f "frontend/node_modules/seek2mp4/package.json" ]]; then
  echo "[Lần đầu chạy] Đang tự động cài đặt môi trường local..."
  bash "${SCRIPT_DIR}/setup.sh"
fi

echo "Đang khởi động Web Studio và tự động mở trình duyệt..."
echo "(Nhấn Ctrl+C trong cửa sổ này khi muốn tắt server.)"
echo ""
exec "${SCRIPT_DIR}/lcs" studio --host 127.0.0.1 --port 6868 --auto-port --open-browser
