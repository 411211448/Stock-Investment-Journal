@echo off
call "%~dp0run_daily_update.cmd" %*
echo.
echo Result: %ERRORLEVEL%   ^(0=success, 1=failed, 2=partial^)
echo Report: stock_price_update_status.json
pause
