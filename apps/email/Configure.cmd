@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist .env (
    copy /-y .env.example .env >nul
    if errorlevel 1 exit /b 1
)
notepad.exe ".env"
