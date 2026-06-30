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

echo Executando auditoria somente leitura do banco SQLite...
echo.
"%PYTHON_EXE%" "scripts\auditar_banco.py" %*
set "RESULTADO=%ERRORLEVEL%"

echo.
if "%RESULTADO%"=="0" (
    echo Auditoria concluída sem inconsistências nas verificações executadas.
) else if "%RESULTADO%"=="1" (
    echo Auditoria concluída com pontos de atenção.
) else (
    echo Auditoria concluída com erros ou inconsistências que precisam ser revisados.
)

echo Nenhum registro, tabela ou configuração do banco foi alterado.
pause
exit /b %RESULTADO%