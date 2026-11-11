@echo off
setlocal
cd /d "%~dp0"
if not exist "docs\site\dist\index.html" (
    uv run --no-dev python scripts\build_docs.py
    if errorlevel 1 (
        pause
        exit /b 1
    )
)
start "" "%~dp0docs\site\dist\index.html"
