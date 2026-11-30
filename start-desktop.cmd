@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" if not exist ".build-venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto failed
)
set "VD_PYTHON=.build-venv\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "VD_PYTHON=.venv\Scripts\python.exe"
"%VD_PYTHON%" -c "import tkinter,requests,websocket" >nul 2>nul
if errorlevel 1 (
    "%VD_PYTHON%" -m pip install -r bridge\requirements.txt
    if errorlevel 1 goto failed
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0start-desktop.ps1"
if errorlevel 1 goto failed
exit /b 0
:failed
echo VoiceDock could not start. Check that Python 3.10 or later and internet access are available.
pause
exit /b 1
