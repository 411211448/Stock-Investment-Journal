@echo off
setlocal
pushd "%~dp0"
if not exist "%~dp0.venv\Scripts\python.exe" (
  py -3 -m venv "%~dp0.venv"
  if errorlevel 1 goto failed
)
"%~dp0.venv\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 goto failed
call "%~dp0修復並立即更新.cmd"
"%~dp0.venv\Scripts\python.exe" "%~dp0app.py"
popd
exit /b
:failed
echo Setup failed. Please capture this window.
pause
popd
exit /b 1
