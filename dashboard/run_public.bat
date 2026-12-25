@echo off
REM Smart Cafe OS - public link from THIS PC (free, no account): Cloudflare Quick Tunnel.
REM Starts the dashboard, then prints a link like https://xxxx.trycloudflare.com that works from any phone.
REM The link changes every time you run this, and works only while this PC and this window stay on.
cd /d "%~dp0"
where uv >nul 2>nul || goto :nouv
where cloudflared >nul 2>nul || (
  echo Installing cloudflared one time...
  winget install --id Cloudflare.cloudflared -e --accept-source-agreements --accept-package-agreements
  echo.
  echo Done. Close this window and double-click run_public.bat again.
  pause
  goto :eof
)
start "Smart Cafe server" cmd /k uv run --no-project --with-requirements requirements.txt python -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
echo.
echo ================================================================
echo  Wait for the line with  https://....trycloudflare.com  below.
echo  That is your public link (add /order, /judges or /sim to it).
echo  Keep this window open. Ctrl+C here stops the public link.
echo ================================================================
echo.
timeout /t 8 >nul
cloudflared tunnel --url http://127.0.0.1:8000
goto :eof
:nouv
echo uv was not found. Install it with:  winget install astral-sh.uv   then open a new window and run this again.
pause
