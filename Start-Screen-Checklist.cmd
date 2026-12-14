@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%~dp0src"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONUTF8=1"
set "TT_PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%TT_PYTHON%" set "TT_PYTHON=%USERPROFILE%\TouchTrace\.venv\Scripts\python.exe"
if not exist "%TT_PYTHON%" (
    echo Missing TouchTrace Python environment. Run uv sync in this folder.
    exit /b 1
)
"%TT_PYTHON%" -B -X utf8 -c "from touchtrace.cli import app; app()" huawei-agent --port 8061 --state-dir "%USERPROFILE%\.touchtrace\screen-control-public" %*
exit /b %errorlevel%
