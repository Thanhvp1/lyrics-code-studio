@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
call "%~dp0lcs.bat" doctor
echo.
echo Nhan phim bat ky de dong cua so.
pause >nul
endlocal
