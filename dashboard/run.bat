@echo off
REM Smart Cafe OS dashboard - double-click to start, then open http://127.0.0.1:8000
REM Uses uv (https://docs.astral.sh/uv/): it fetches Python and the packages in requirements.txt by itself.
cd /d "%~dp0"
where uv >nul 2>nul || goto :nouv
echo Dashboard: http://127.0.0.1:8000   Judges panel: http://127.0.0.1:8000/judges   (Ctrl+C to stop)
uv run --no-project --with-requirements requirements.txt python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
goto :eof
:nouv
echo uv was not found. Install it with:  winget install astral-sh.uv   then open a new window and run this again.
pause
