FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    DEBIAN_FRONTEND=noninteractive

# Install system dependencies: FFmpeg, Chromium/Electron libs (for SEEK2MP4 & Remotion), Vietnamese/mono fonts, and Node.js 22
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ffmpeg \
    chromium \
    fonts-noto-core \
    fonts-liberation \
    fonts-jetbrains-mono \
    ca-certificates \
    && (apt-get install -y --no-install-recommends libnss3 libgtk-3-0t64 libgbm1 libasound2t64 libxkbcommon0 libdrm2 \
        || apt-get install -y --no-install-recommends libnss3 libgtk-3-0 libgbm1 libasound2 libxkbcommon0 libdrm2) \
    && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
    && apt-get install -y --no-install-recommends nodejs \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies (CPU-only PyTorch wheels to keep image lean)
COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir torch torchaudio --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir -r requirements.txt

# Install frontend dependencies and setup SEEK2MP4 runtime
COPY frontend/package.json frontend/package-lock.json ./frontend/
RUN npm --prefix frontend ci \
    && (npx --prefix frontend seek2mp4 setup || true)

COPY . .
RUN npm --prefix frontend run build \
    && (node frontend/scripts/render.mjs bundle || true) \
    && chmod +x lcs setup.sh run_studio.sh CHAY_NGAY_MAC.command

EXPOSE 6868

CMD ["python", "-m", "backend.cli", "studio", "--host", "0.0.0.0", "--port", "6868"]
