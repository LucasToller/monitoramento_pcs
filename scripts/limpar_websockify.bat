@echo off
setlocal
cd /d "%~dp0\.."

echo Limpando processos e portas Websockify desta instalacao...

set "PYTHON_EXE=.\.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=python"

"%PYTHON_EXE%" -c "from app_core.database import init_db; from app_core.vnc_service import cleanup_stale_websockify_processes; init_db(); resultado = cleanup_stale_websockify_processes(); raise SystemExit(1 if resultado.status == 'failure' else 0)"
if errorlevel 1 (
    echo.
    echo A rotina encontrou uma falha. Consulte o resumo acima e logs\websockify_errors.log.
    exit /b 1
)

echo.
echo Rotina finalizada. Consulte o status informado acima.
pause