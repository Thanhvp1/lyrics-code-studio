@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

title Lyrics Code Studio V3 — Local Launcher

echo ================================================================
echo   LYRICS CODE STUDIO V3 (SEEK2MP4 + ANTI-FLASH QA)
echo ================================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [Lan dau chay] Dang tu dong cai dat moi truong local...
    call "%~dp0setup.bat"
    if errorlevel 1 (
        echo.
        echo [LOI] Qua trinh cai dat gap su co. Nhan phim bat ky de thoat.
        pause >nul
        exit /b 1
    )
) else if not exist "frontend\node_modules\seek2mp4\package.json" (
    echo [Cap nhat goi] Dang bo sung thu vien Frontend ^& SEEK2MP4...
    call "%~dp0setup.bat"
    if errorlevel 1 (
        echo.
        echo [LOI] Qua trinh cai dat gap su co. Nhan phim bat ky de thoat.
        pause >nul
        exit /b 1
    )
)

echo Dang khoi dong Web Studio va tu dong mo trinh duyet...
echo (Nhan Ctrl+C trong cua so nay khi muon tat server.)
echo.
call "%~dp0lcs.bat" studio --host 127.0.0.1 --port 6868 --auto-port --open-browser
if errorlevel 1 (
    echo.
    echo [LOI] Server da dung dot ngot. Nhan phim bat ky de thoat.
    pause >nul
    exit /b 1
)
endlocal
