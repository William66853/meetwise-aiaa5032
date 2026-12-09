@echo off
cd /d "%~dp0.."
py -3 --version >nul 2>&1
if not errorlevel 1 (
    py -3 meeting_app\server.py
    goto end
)
python --version >nul 2>&1
if not errorlevel 1 (
    python meeting_app\server.py
    goto end
)
if exist "%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" (
    "%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" meeting_app\server.py
    goto end
)
echo Python 3 was not found. Install Python and run this file again.
:end
pause
