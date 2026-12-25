@echo off
REM Called by run.bat, run_public.bat and run_phone.bat: keeps the packages in dashboard\.venv.
REM (Letting uv build a temporary environment on every start made the server take 40-70 s to open.)
where uv >nul 2>nul || goto :nouv
if not exist ".venv\Scripts\python.exe" (
  echo First run: preparing the packages, about one minute, only this time...
  uv venv -q .venv || goto :bad
)
uv pip install -q --compile-bytecode --python .venv\Scripts\python.exe -r requirements.txt || goto :bad
exit /b 0
:bad
echo Could not prepare the packages. Check the internet connection and run this again.
pause
exit /b 1
:nouv
echo uv was not found. Install it with:  winget install astral-sh.uv   then open a new window and run this again.
pause
exit /b 1
