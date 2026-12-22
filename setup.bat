@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "ROOT_DIR=%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

if exist "%ROOT_DIR%runtime\node" set "PATH=%ROOT_DIR%runtime\node;%PATH%"
if exist "%ROOT_DIR%runtime\ffmpeg" set "PATH=%ROOT_DIR%runtime\ffmpeg;%PATH%"
if exist "%ROOT_DIR%runtime\ffmpeg\bin" set "PATH=%ROOT_DIR%runtime\ffmpeg\bin;%PATH%"
if exist "%ROOT_DIR%runtime\uv" set "PATH=%ROOT_DIR%runtime\uv;%PATH%"

echo ================================================================
echo   Lyrics Code Studio V3 — Auto-Bootstrap Setup (Windows 64-bit)
echo ================================================================
echo.

:: ---- [1/5] Check Python 3.10-3.12 (ignore WindowsApps stub) or bootstrap via portable uv ----
set "PY_BIN="
for %%P in (python.exe python3.exe) do (
    if not defined PY_BIN (
        for /f "delims=" %%F in ('where %%P 2^>nul') do (
            echo %%F | findstr /I "WindowsApps" >nul
            if errorlevel 1 (
                "%%F" -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,12) else 1)" >nul 2>&1
                if not errorlevel 1 set "PY_BIN=%%F"
            )
        )
    )
)

if not exist ".venv\Scripts\python.exe" (
    if defined PY_BIN (
        echo [1/5] Creating .venv with system Python: !PY_BIN!
        "!PY_BIN!" -m venv .venv || exit /b 1
    ) else (
        echo [1/5] Python 3.10-3.12 not found — downloading portable uv + Python 3.12...
        if not exist "runtime\uv\uv.exe" (
            mkdir "runtime\uv" 2>nul
            powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip' -OutFile 'runtime\uv\uv.zip'; Expand-Archive -Force -Path 'runtime\uv\uv.zip' -DestinationPath 'runtime\uv'; Remove-Item -Force 'runtime\uv\uv.zip'" || exit /b 1
        )
        "runtime\uv\uv.exe" venv .venv --python 3.12 --seed || exit /b 1
    )
) else (
    echo [1/5] Reusing existing .venv
)

:: ---- [2/5] Check Node.js >= 22.12 or download portable Node 22.14.0 win-x64 ----
set "NODE_OK=0"
where node >nul 2>&1
if not errorlevel 1 (
    node -e "const [M,m]=process.versions.node.split('.').map(Number); process.exit((M>22||(M===22&&m>=12))?0:1)" >nul 2>&1
    if not errorlevel 1 set "NODE_OK=1"
)
if "!NODE_OK!"=="0" (
    echo [2/5] Node.js ^>= 22.12 not found — downloading portable Node.js v22.14.0 into runtime\node...
    mkdir "runtime\node_tmp" 2>nul
    powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://nodejs.org/dist/v22.14.0/node-v22.14.0-win-x64.zip' -OutFile 'runtime\node_tmp\node.zip'; Expand-Archive -Force -Path 'runtime\node_tmp\node.zip' -DestinationPath 'runtime\node_tmp'; if (Test-Path 'runtime\node') { Remove-Item -Recurse -Force 'runtime\node' }; Move-Item 'runtime\node_tmp\node-v22.14.0-win-x64' 'runtime\node'; Remove-Item -Recurse -Force 'runtime\node_tmp'" || exit /b 1
    set "PATH=%ROOT_DIR%runtime\node;%PATH%"
) else (
    for /f "delims=" %%V in ('node --version') do echo [2/5] Using Node.js %%V
)

:: ---- [3/5] Check FFmpeg / FFprobe or download static GPL build ----
set "FF_OK=0"
where ffmpeg >nul 2>&1 && where ffprobe >nul 2>&1 && set "FF_OK=1"
if "!FF_OK!"=="0" (
    echo [3/5] FFmpeg not found — downloading portable FFmpeg GPL win64 into runtime\ffmpeg...
    mkdir "runtime\ff_tmp" 2>nul
    mkdir "runtime\ffmpeg" 2>nul
    powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -Uri 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip' -OutFile 'runtime\ff_tmp\ffmpeg.zip'; Expand-Archive -Force -Path 'runtime\ff_tmp\ffmpeg.zip' -DestinationPath 'runtime\ff_tmp'; $bin = Get-ChildItem -Path 'runtime\ff_tmp' -Filter 'ffmpeg.exe' -Recurse | Select-Object -First 1; Copy-Item -Force (Join-Path $bin.DirectoryName 'ffmpeg.exe') 'runtime\ffmpeg\ffmpeg.exe'; Copy-Item -Force (Join-Path $bin.DirectoryName 'ffprobe.exe') 'runtime\ffmpeg\ffprobe.exe'; Remove-Item -Recurse -Force 'runtime\ff_tmp'" || exit /b 1
    set "PATH=%ROOT_DIR%runtime\ffmpeg;%PATH%"
) else (
    echo [3/5] FFmpeg ^& FFprobe OK
)

:: ---- [4/5] Install Python packages (CUDA cu124 if NVIDIA GPU present, else CPU) ----
echo [4/5] Installing Python AI dependencies...
".venv\Scripts\python.exe" -m pip install --upgrade pip || exit /b 1
where nvidia-smi >nul 2>&1
if not errorlevel 1 (
    echo       NVIDIA GPU detected — installing PyTorch CUDA 12.4 wheels...
    ".venv\Scripts\pip.exe" install torch torchaudio --index-url https://download.pytorch.org/whl/cu124 || ".venv\Scripts\pip.exe" install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
) else (
    echo       Installing CPU PyTorch wheels (smaller download)...
    ".venv\Scripts\pip.exe" install torch torchaudio --index-url https://download.pytorch.org/whl/cpu
)
".venv\Scripts\pip.exe" install -r requirements.txt || exit /b 1

:: ---- [5/5] Install Frontend, SEEK2MP4 runtime, build UI & pre-warm Remotion bundle ----
echo [5/5] Installing frontend packages ^& setting up SEEK2MP4 engine...
call npm --prefix frontend install || exit /b 1
call npx --prefix frontend seek2mp4 setup --apply-gpu-pref || call npx --prefix frontend seek2mp4 setup || echo [WARN] seek2mp4 setup skipped (will fallback to Remotion)
".venv\Scripts\python.exe" jizura_core\build_web.py --emit-engine || exit /b 1
call npm --prefix frontend run build || exit /b 1
".venv\Scripts\python.exe" jizura_core\build_web.py --emit-pages --check || exit /b 1
node frontend\scripts\render.mjs bundle || echo [WARN] Remotion bundle pre-warm skipped (will bundle on first render)

echo.
call "%~dp0lcs.bat" doctor
echo.
echo === Cai dat hoan tat! ===
echo   Mo Web Studio    : CHAY_NGAY_WINDOWS.bat
echo   Tai model offline: TAI_MODEL_OFFLINE.bat
echo   Kiem tra may     : KIEM_TRA_HE_THONG.bat
endlocal
