@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo Run Install.cmd first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" windows_deploy.py start
set "rc=%errorlevel%"
pause
exit /b %rc%
