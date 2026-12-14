@echo off
REM Smart Cafe OS dashboard - open it from a phone on the SAME Wi-Fi.
REM Note: there is no login yet. Use only on your own/home Wi-Fi, never on public Wi-Fi.
REM Uses uv (https://docs.astral.sh/uv/): it fetches Python and the packages in requirements.txt by itself.
cd /d "%~dp0"
where uv >nul 2>nul || goto :nouv
echo.
echo ================================================================
echo  On this PC:     http://127.0.0.1:8000   (judges: /judges)
echo  On your phone (same Wi-Fi), open one of these:
for /f "usebackq delims=" %%i in (`powershell -NoProfile -Command "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -notmatch 'Loopback|vEthernet|VMware|VirtualBox' -and $_.IPAddress -notlike '169.254*' }).IPAddress"`) do echo     http://%%i:8000
echo  If Windows asks about the firewall, allow "Private networks" only.
echo ================================================================
echo.
uv run --no-project --with-requirements requirements.txt python -m uvicorn backend.app:app --host 0.0.0.0 --port 8000
goto :eof
:nouv
echo uv was not found. Install it with:  winget install astral-sh.uv   then open a new window and run this again.
pause
