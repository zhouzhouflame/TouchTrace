@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\touchtrace.exe" (
  echo Please run uv sync --no-dev in this project first.
  pause
  exit /b 1
)
".venv\Scripts\touchtrace.exe" huawei-agent --port 8058 --state-dir "%USERPROFILE%\.touchtrace\huawei-agent-library"
if errorlevel 1 pause
