@echo off
setlocal
cd /d "%~dp0.."
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" scripts\backup_banco.py
) else (
    python scripts\backup_banco.py
)
endlocal