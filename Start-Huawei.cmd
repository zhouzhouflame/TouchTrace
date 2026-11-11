@echo off
setlocal
cd /d "%~dp0"
uv run --no-dev touchtrace huawei
if errorlevel 1 pause
