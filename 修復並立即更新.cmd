@echo off
setlocal
pushd "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_schedule.ps1"
if errorlevel 1 (
  echo Schedule installation failed. Please capture this window.
  pause
  popd
  exit /b 1
)
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" -X utf8 "%~dp0update_prices_job.py"
) else (
  py -3 -X utf8 "%~dp0update_prices_job.py"
)
echo.
echo Check price_job_status.json for the actual data date and any errors.
pause
popd
