@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m pcguvnah
) else (
    python -m pcguvnah
)
if errorlevel 1 pause
