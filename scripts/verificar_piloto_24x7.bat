@echo off
setlocal
cd /d "%~dp0.."
set "PYTHON=%CD%\.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo ERRO: Python da .venv nao encontrado em "%PYTHON%".
    pause
    exit /b 1
)
"%PYTHON%" scripts\verificar_piloto_24x7.py
set "EXIT_CODE=%ERRORLEVEL%"
pause
exit /b %EXIT_CODE%