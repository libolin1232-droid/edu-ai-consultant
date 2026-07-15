@echo off
setlocal
cd /d "%~dp0"

set "PYTHON_COMMAND=python"
if exist ".venv\Scripts\python.exe" set "PYTHON_COMMAND=.venv\Scripts\python.exe"

%PYTHON_COMMAND% -m app.scripts.dispatch_notifications %*
exit /b %ERRORLEVEL%
