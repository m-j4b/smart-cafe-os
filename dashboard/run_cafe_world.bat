@echo off
REM Smart Cafe OS - the cafe as an always-running game.
REM 1) starts the server (the system: cameras/YOLO, agent, cashier, reports), unless it already runs
REM 2) opens the 3D cafe (Unity WebGL /sim) in its OWN Chrome window. That window is the cafe: it drives the day.
REM    Chrome runs it without background throttling, so the game keeps going when the window is covered or
REM    minimised. Keep that window open (minimised is fine). Everyone else opens the dashboard and only watches.
REM The day opens and closes by itself every day. "Close the day" on the dashboard keeps it closed until "Start".
cd /d "%~dp0"
netstat -ano | findstr /r /c:"127.0.0.1:8000 .*LISTENING" /c:"0.0.0.0:8000 .*LISTENING" >nul && goto :open
call "%~dp0_env.bat" || goto :eof
start "Smart Cafe server" cmd /k .venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
echo Starting the server...
:wait
timeout /t 2 >nul
netstat -ano | findstr /r /c:"127.0.0.1:8000 .*LISTENING" >nul || goto :wait
:open
set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%LocalAppData%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" (
  echo Chrome was not found. Install Google Chrome, or open http://127.0.0.1:8000/sim/ yourself and keep that tab in front.
  pause
  goto :eof
)
start "" "%CHROME%" --user-data-dir="%LocalAppData%\SmartCafeWorld" --app=http://127.0.0.1:8000/sim/ --window-size=1280,760 --disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows --disable-features=CalculateNativeWinOcclusion,IntensiveWakeUpThrottling --autoplay-policy=no-user-gesture-required
start "" http://127.0.0.1:8000/
