@echo off
setlocal
set "PYTHONPATH=%~dp0src"
set "PYTHONUTF8=1"
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -m evo_ma.integration.team_chat
) else if exist "%~dp0..\..\.venv\Scripts\python.exe" (
    "%~dp0..\..\.venv\Scripts\python.exe" -m evo_ma.integration.team_chat
) else (
    python -m evo_ma.integration.team_chat
)
exit /b %errorlevel%
