@echo off
setlocal
pushd "%~dp0"
if exist "%~dp0.venv\Scripts\python.exe" (
  "%~dp0.venv\Scripts\python.exe" "%~dp0download_daily_prices.py" %*
) else (
  py -3 "%~dp0download_daily_prices.py" %*
)
set "STOCK_UPDATE_RESULT=%ERRORLEVEL%"
popd
exit /b %STOCK_UPDATE_RESULT%
