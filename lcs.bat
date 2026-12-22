@echo off
setlocal
set "SCRIPT_DIR=%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
if exist "%SCRIPT_DIR%runtime\node" set "PATH=%SCRIPT_DIR%runtime\node;%PATH%"
if exist "%SCRIPT_DIR%runtime\ffmpeg" set "PATH=%SCRIPT_DIR%runtime\ffmpeg;%PATH%"
if exist "%SCRIPT_DIR%runtime\ffmpeg\bin" set "PATH=%SCRIPT_DIR%runtime\ffmpeg\bin;%PATH%"
set "PYTHONPATH=%SCRIPT_DIR%;%PYTHONPATH%"
if not exist "%SCRIPT_DIR%.venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment not found. Please run setup.bat or CHAY_NGAY_WINDOWS.bat first.
    exit /b 1
)
"%SCRIPT_DIR%.venv\Scripts\python.exe" -m backend.cli %*
endlocal
