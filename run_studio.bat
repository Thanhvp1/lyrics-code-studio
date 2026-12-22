@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if "%PORT%"=="" set "PORT=6868"
if "%HOST%"=="" set "HOST=127.0.0.1"
if not exist ".venv\Scripts\python.exe" (
    call "%~dp0setup.bat" || exit /b 1
)
echo Starting Lyrics Code Studio V3 at http://%HOST%:%PORT%
call "%~dp0lcs.bat" studio --host %HOST% --port %PORT% --auto-port --open-browser
endlocal
