@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

set "REPO_URL=https://github.com/Thanhvp1/lyrics-code-studio.git"
set "TARGET_ROOT=D:\01. Project AI\Repo"
set "TARGET_DIR=%TARGET_ROOT%\lyrics-code-studio"

echo ================================================================
echo   Lyrics Code Studio V3 — Clone / Update vao D:\01. Project AI\Repo
echo ================================================================
echo.

if exist "%~dp0.git" (
    echo [Cap nhat] Dang keo ban moi nhat tu GitHub...
    cd /d "%~dp0"
    git pull --ff-only || pause
    echo.
    echo Da cap nhat xong! Ban co the bam dup CHAY_NGAY_WINDOWS.bat.
    pause
    exit /b 0
)

if not exist "%TARGET_ROOT%" (
    mkdir "%TARGET_ROOT%" || (
        echo [LOI] Khong the tao thu muc "%TARGET_ROOT%".
        pause
        exit /b 1
    )
)

where git >nul 2>&1 || (
    echo [LOI] May chua cai Git. Tai tai: https://git-scm.com/download/win
    echo Hoac tai file LyricsCodeStudio-V3-Full-Local-Laptop.zip tu GitHub Releases!
    pause
    exit /b 1
)

if exist "%TARGET_DIR%\.git" (
    echo [Cap nhat] Repo da ton tai tai "%TARGET_DIR%", dang git pull...
    cd /d "%TARGET_DIR%"
    git pull --ff-only || pause
) else (
    echo [Clone] Dang tai repo ve "%TARGET_DIR%"...
    git clone "%REPO_URL%" "%TARGET_DIR%" || (
        echo [LOI] Clone that bai. Vui long kiem tra dang nhap GitHub (repo Private).
        pause
        exit /b 1
    )
)

echo.
echo === HOAN TAT: "%TARGET_DIR%" ===
set /p RUN_NOW="Ban co muon chay CHAY_NGAY_WINDOWS.bat ngay bay gio khong? (Y/N): "
if /I "%RUN_NOW%"=="Y" (
    start "" "%TARGET_DIR%\CHAY_NGAY_WINDOWS.bat"
)
endlocal
