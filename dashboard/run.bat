@echo off
REM Smart Cafe OS dashboard - double-click to start, then open http://127.0.0.1:8000
REM Uses uv (https://docs.astral.sh/uv/): it fetches Python and the packages in requirements.txt by itself.
cd /d "%~dp0"
netstat -ano | findstr /r /c:"127.0.0.1:8000 .*LISTENING" /c:"0.0.0.0:8000 .*LISTENING" >nul && goto :already
call "%~dp0_env.bat" || goto :eof
echo Dashboard: http://127.0.0.1:8000   Judges panel: http://127.0.0.1:8000/judges   (Ctrl+C to stop)
.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
goto :eof
:already
echo The server is already running in another window: http://127.0.0.1:8000
echo To restart it, close that window first, then run this again.
pause
