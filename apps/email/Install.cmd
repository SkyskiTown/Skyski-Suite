@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || goto fail
if exist ".venv\Scripts\python.exe" goto dependencies
py -3.12 -c "import sys" >nul 2>&1
if not errorlevel 1 (
    py -3.12 -m venv .venv
    if errorlevel 1 goto fail
    goto dependencies
)
py -3.13 -c "import sys" >nul 2>&1
if not errorlevel 1 (
    py -3.13 -m venv .venv
    if errorlevel 1 goto fail
    goto dependencies
)
python -c "import sys; sys.exit(0 if sys.version_info[:2] in [(3,12),(3,13)] else 1)" >nul 2>&1
if errorlevel 1 goto nopython
python -m venv .venv
if errorlevel 1 goto fail
:dependencies
".venv\Scripts\python.exe" -c "import sys; sys.exit(0 if sys.version_info[:2] in [(3,12),(3,13)] else 1)"
if errorlevel 1 goto nopython
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto fail
".venv\Scripts\python.exe" windows_deploy.py setup
if errorlevel 1 goto fail
echo Installation complete. Edit .env with Configure.cmd, then run Start.cmd.
pause
exit /b 0
:nopython
echo Please install 64-bit Python 3.12 or 3.13 from https://www.python.org/downloads/windows/
echo If .venv was created with another Python version, remove only .venv and rerun.
:fail
echo Installation did not complete. See the error above.
pause
exit /b 1
