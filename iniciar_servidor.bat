@echo off
setlocal EnableExtensions
cd /d "%~dp0"

rem Por padrao, duplo clique e execucao pelo terminal usam o modo manual.
rem Use "automatico" somente quando nao quiser aguardar uma tecla ao encerrar.
set "MODO_EXECUCAO=%~1"
if not defined MODO_EXECUCAO set "MODO_EXECUCAO=manual"

set "RUN_SCRIPT=%CD%\run_waitress.py"
set "ENV_FILE=%CD%\.env"
set "PYTHON_CMD="
set "PYTHON_DESC="

if not exist "%RUN_SCRIPT%" (
    echo.
    echo ERRO: arquivo run_waitress.py nao encontrado em:
    echo %RUN_SCRIPT%
    goto :falha
)

if not exist "%ENV_FILE%" (
    echo.
    echo ERRO: arquivo .env nao encontrado em:
    echo %ENV_FILE%
    goto :falha
)

rem Na empresa, prioriza o Python do ambiente virtual.
if exist "%CD%\.venv\Scripts\python.exe" (
    set "PYTHON_CMD=%CD%\.venv\Scripts\python.exe"
    set "PYTHON_DESC=Ambiente virtual .venv"
    goto :python_encontrado
)

rem Em casa, sem ambiente virtual, tenta primeiro o Python Launcher do Windows.
where py >nul 2>&1
if not errorlevel 1 (
    set "PYTHON_CMD=py"
    set "PYTHON_DESC=Python Launcher do Windows"
    goto :python_encontrado
)

rem Ultima alternativa: comando python disponivel no PATH.
where python >nul 2>&1
if not errorlevel 1 (
    set "PYTHON_CMD=python"
    set "PYTHON_DESC=Python instalado no PATH"
    goto :python_encontrado
)

echo.
echo ERRO: nenhuma instalacao do Python foi encontrada.
echo.
echo Na empresa, confirme a existencia de:
echo %CD%\.venv\Scripts\python.exe
echo.
echo Em casa, confirme se os comandos "py" ou "python" funcionam no terminal.
goto :falha

:python_encontrado
echo Iniciando Monitoramento de Computadores com Waitress...
echo Pasta do projeto: %CD%
echo Python utilizado: %PYTHON_DESC%
echo.

rem -u mostra os logs imediatamente no console.
"%PYTHON_CMD%" -u "%RUN_SCRIPT%"
set "EXIT_CODE=%ERRORLEVEL%"

echo.
if "%EXIT_CODE%"=="0" (
    echo Servidor encerrado normalmente.
) else (
    echo ERRO: o servidor foi encerrado com codigo %EXIT_CODE%.
    echo Consulte as mensagens acima e os arquivos da pasta logs.
)
goto :finalizar

:falha
set "EXIT_CODE=1"

:finalizar
if /I not "%MODO_EXECUCAO%"=="automatico" (
    echo.
    pause
)

exit /b %EXIT_CODE%