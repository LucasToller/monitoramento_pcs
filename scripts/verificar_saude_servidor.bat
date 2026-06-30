@echo off
setlocal
cd /d "%~dp0.."
set "PYTHON=%CD%\.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo ERRO: Python da .venv nao encontrado em "%PYTHON%".
    exit /b 1
)
"%PYTHON%" scripts\verificar_saude_servidor.py --wait 120
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" pause
exit /b %EXIT_CODE%