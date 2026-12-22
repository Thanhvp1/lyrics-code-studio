#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${SCRIPT_DIR}"

export PYTHONUTF8=1
export PYTHONIOENCODING=utf-8
[[ -d "${SCRIPT_DIR}/runtime/node/bin" ]] && export PATH="${SCRIPT_DIR}/runtime/node/bin:${PATH}"
[[ -d "${SCRIPT_DIR}/runtime/ffmpeg" ]] && export PATH="${SCRIPT_DIR}/runtime/ffmpeg:${PATH}"
[[ -d "${SCRIPT_DIR}/runtime/ffmpeg/bin" ]] && export PATH="${SCRIPT_DIR}/runtime/ffmpeg/bin:${PATH}"
[[ -d "${SCRIPT_DIR}/runtime/uv" ]] && export PATH="${SCRIPT_DIR}/runtime/uv:${PATH}"

OS_NAME="$(uname -s)"
ARCH_NAME="$(uname -m)"

echo "================================================================"
echo "  Lyrics Code Studio V3 — Auto-Bootstrap Setup (${OS_NAME} / ${ARCH_NAME})"
echo "================================================================"

# ---- [1/5] Python 3.10-3.12 .venv (system python or portable uv) ----
find_py() {
  for cand in python3.12 python3.11 python3.10 python3; do
    if command -v "${cand}" >/dev/null 2>&1; then
      if "${cand}" -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,12) else 1)" >/dev/null 2>&1; then
        command -v "${cand}"
        return 0
      fi
    fi
  done
  return 1
}

if [[ ! -x ".venv/bin/python" ]]; then
  if PY_BIN="$(find_py)"; then
    echo "[1/5] Creating .venv with ${PY_BIN}..."
    "${PY_BIN}" -m venv .venv
  else
    echo "[1/5] Python 3.10-3.12 not found — bootstrapping via portable uv..."
    mkdir -p runtime/uv
    case "${OS_NAME}-${ARCH_NAME}" in
      Darwin-arm64) UV_TRIPLE="aarch64-apple-darwin" ;;
      Darwin-x86_64) UV_TRIPLE="x86_64-apple-darwin" ;;
      Linux-x86_64) UV_TRIPLE="x86_64-unknown-linux-gnu" ;;
      Linux-aarch64) UV_TRIPLE="aarch64-unknown-linux-gnu" ;;
      *) echo "[ERROR] Unsupported architecture for auto-uv: ${OS_NAME}-${ARCH_NAME}. Install Python 3.12 manually."; exit 1 ;;
    esac
    curl -fsSL "https://github.com/astral-sh/uv/releases/latest/download/uv-${UV_TRIPLE}.tar.gz" | tar -xz -C runtime/uv --strip-components=1
    runtime/uv/uv venv .venv --python 3.12 --seed
  fi
else
  echo "[1/5] Reusing existing .venv"
fi

# ---- [2/5] Node.js >= 22.12 (portable install into runtime/node if missing/older) ----
node_ok() {
  command -v node >/dev/null 2>&1 || return 1
  node -e "const [M,m]=process.versions.node.split('.').map(Number); process.exit((M>22||(M===22&&m>=12))?0:1)" >/dev/null 2>&1
}

if ! node_ok; then
  echo "[2/5] Node.js >= 22.12 not found — downloading portable Node.js v22.14.0 into runtime/node..."
  case "${OS_NAME}-${ARCH_NAME}" in
    Darwin-arm64) NODE_PKG="node-v22.14.0-darwin-arm64" ;;
    Darwin-x86_64) NODE_PKG="node-v22.14.0-darwin-x64" ;;
    Linux-x86_64) NODE_PKG="node-v22.14.0-linux-x64" ;;
    Linux-aarch64) NODE_PKG="node-v22.14.0-linux-arm64" ;;
    *) echo "[ERROR] Install Node.js 22.12+ manually from https://nodejs.org"; exit 1 ;;
  esac
  rm -rf runtime/node_tmp runtime/node
  mkdir -p runtime/node_tmp
  curl -fsSL "https://nodejs.org/dist/v22.14.0/${NODE_PKG}.tar.gz" | tar -xz -C runtime/node_tmp
  mv "runtime/node_tmp/${NODE_PKG}" runtime/node
  rm -rf runtime/node_tmp
  export PATH="${SCRIPT_DIR}/runtime/node/bin:${PATH}"
else
  echo "[2/5] Using Node.js $(node --version)"
fi

# ---- [3/5] FFmpeg / FFprobe ----
if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
  if [[ "${OS_NAME}" == "Darwin" ]] && command -v brew >/dev/null 2>&1; then
    echo "[3/5] Installing FFmpeg via Homebrew..."
    brew install ffmpeg
  elif [[ "${OS_NAME}" == "Linux" ]] && [[ "${ARCH_NAME}" == "x86_64" ]]; then
    echo "[3/5] FFmpeg not found — downloading static Linux x64 FFmpeg into runtime/ffmpeg..."
    mkdir -p runtime/ff_tmp runtime/ffmpeg
    curl -fsSL "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-linux64-gpl.tar.xz" | tar -xJ -C runtime/ff_tmp
    cp "$(find runtime/ff_tmp -type f -name ffmpeg | head -n1)" runtime/ffmpeg/ffmpeg
    cp "$(find runtime/ff_tmp -type f -name ffprobe | head -n1)" runtime/ffmpeg/ffprobe
    chmod +x runtime/ffmpeg/ffmpeg runtime/ffmpeg/ffprobe
    rm -rf runtime/ff_tmp
    export PATH="${SCRIPT_DIR}/runtime/ffmpeg:${PATH}"
  else
    echo "[ERROR] Missing ffmpeg/ffprobe."
    echo "        macOS : brew install ffmpeg"
    echo "        Linux : sudo apt-get install -y ffmpeg"
    exit 1
  fi
else
  echo "[3/5] FFmpeg & FFprobe OK"
fi

# ---- [4/5] Python AI dependencies (CUDA auto on Linux NVIDIA, CPU otherwise) ----
echo "[4/5] Installing Python AI dependencies..."
.venv/bin/python -m pip install --upgrade pip
if [[ "${OS_NAME}" == "Linux" ]]; then
  if command -v nvidia-smi >/dev/null 2>&1; then
    echo "      NVIDIA GPU detected — installing PyTorch CUDA wheels..."
    .venv/bin/pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu124 || \
      .venv/bin/pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
  else
    echo "      No NVIDIA GPU detected on Linux — installing CPU-only PyTorch wheels..."
    .venv/bin/pip install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
  fi
fi
.venv/bin/pip install -r requirements.txt

# ---- [5/5] Frontend deps, SEEK2MP4 runtime, UI build & bundle pre-warm ----
echo "[5/5] Installing frontend packages & setting up SEEK2MP4 engine..."
npm --prefix frontend install
npx --prefix frontend seek2mp4 setup || echo "[WARN] seek2mp4 setup skipped (will fallback to Remotion renderer)"
.venv/bin/python jizura_core/build_web.py --emit-engine
npm --prefix frontend run build
.venv/bin/python jizura_core/build_web.py --emit-pages --check
node frontend/scripts/render.mjs bundle || echo "[WARN] Remotion bundle pre-warm skipped (will bundle on first render)"

chmod +x "${SCRIPT_DIR}/lcs" "${SCRIPT_DIR}/setup.sh" "${SCRIPT_DIR}/run_studio.sh" "${SCRIPT_DIR}/CHAY_NGAY_MAC.command" 2>/dev/null || true

echo ""
"${SCRIPT_DIR}/lcs" doctor
echo ""
echo "=== Setup complete! ==="
echo "  Start Web Studio    : ./run_studio.sh   (macOS: double-click CHAY_NGAY_MAC.command)"
echo "  Preload Offline AI  : ./lcs preload-models"
echo "  Verify anti-flash   : ./lcs verify-video projects/khuc-hat-mung-sinh-nhat"
