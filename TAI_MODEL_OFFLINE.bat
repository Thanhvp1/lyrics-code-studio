@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
echo === Tai truoc Model AI Offline (HTDemucs + faster-whisper large-v3-turbo) ===
echo Sau khi tai xong, app co the tach nhac va phan tich loi offline trong runtime\models\.
echo.
call "%~dp0lcs.bat" preload-models --whisper-model large-v3-turbo
echo.
echo Hoan tat! Nhan phim bat ky de dong cua so.
pause >nul
endlocal
