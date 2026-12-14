@echo off
REM Smart Cafe OS dashboard - double-click to start, then open http://127.0.0.1:8000
cd /d "%~dp0"
if not exist .venv (
  echo Creating virtual environment...
  python -m venv .venv || goto :error
  .venv\Scripts\python -m pip install -q -r requirements.txt || goto :error
)
echo Dashboard: http://127.0.0.1:8000   (Ctrl+C to stop)
.venv\Scripts\python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
goto :eof
:error
echo Setup failed. Make sure Python is installed and you are online for the first run.
pause
