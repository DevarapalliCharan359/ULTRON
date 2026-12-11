@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" main.py %*
    exit /b %ERRORLEVEL%
)
py -3.15 main.py %* 2>nul
if %ERRORLEVEL% NEQ 0 (
    python main.py %*
)
