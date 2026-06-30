@echo off
setlocal

cd /d "%~dp0.."

if not exist ".venv\Scripts\python.exe" (
    echo ERRO: ambiente virtual nao encontrado em .venv\Scripts\python.exe
    echo Rode este script na pasta do projeto ou ajuste o caminho do ambiente virtual.
    pause
    exit /b 1
)

echo Simulando limpeza do repositorio...
".venv\Scripts\python.exe" "scripts\limpar_repositorio.py"

echo.
set /p CONFIRMA="Deseja aplicar a limpeza agora? Digite SIM para confirmar: "
if /I not "%CONFIRMA%"=="SIM" (
    echo Limpeza cancelada.
    pause
    exit /b 0
)

".venv\Scripts\python.exe" "scripts\limpar_repositorio.py" --apply
pause