@echo off
REM Smart Cafe OS dashboard - open it from a phone on the SAME Wi-Fi.
REM Note: there is no login yet. Use only on your own/home Wi-Fi, never on public Wi-Fi.
cd /d "%~dp0"
if not exist .venv (
  echo Creating virtual environment...
  python -m venv .venv || goto :error
  .venv\Scripts\python -m pip install -q -r requirements.txt || goto :error
)
echo.
echo ================================================================
echo  On this PC:     http://127.0.0.1:8000
echo  On your phone (same Wi-Fi), open one of these:
for /f "usebackq delims=" %%i in (`powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -notmatch 'Loopback|vEthernet|VMware|VirtualBox' -and $_.IPAddress -notlike '169.254*' }).IPAddress"`) do echo     http://%%i:8000
echo  If Windows asks about the firewall, allow "Private networks" only.
echo ================================================================
echo.
.venv\Scripts\python -m uvicorn backend.app:app --host 0.0.0.0 --port 8000
goto :eof
:error
echo Setup failed. Make sure Python is installed and you are online for the first run.
pause
