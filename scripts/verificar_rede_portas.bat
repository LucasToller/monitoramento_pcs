@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0.."

if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else (
    where python >nul 2>&1
    if errorlevel 1 (
        echo ERRO: Python não encontrado e o ambiente .venv não existe.
        echo Crie o ambiente virtual ou ajuste o caminho do Python.
        pause
        exit /b 2
    )
    set "PYTHON_EXE=python"
)

echo Executando diagnóstico seguro de rede, firewall e portas...
echo.
"%PYTHON_EXE%" "scripts\verificar_rede_portas.py" %*
set "RESULTADO=%ERRORLEVEL%"

echo.
if "%RESULTADO%"=="0" (
    echo Diagnóstico concluído sem impedimentos nos testes executados.
) else if "%RESULTADO%"=="1" (
    echo Diagnóstico concluído com pontos de atenção.
) else (
    echo Diagnóstico concluído com erros que precisam ser corrigidos.
)

echo Nenhuma regra de firewall, configuração ou dado do banco foi alterado.
pause
exit /b %RESULTADO%