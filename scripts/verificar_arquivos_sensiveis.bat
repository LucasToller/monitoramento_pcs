@echo off
setlocal
cd /d "%~dp0.."

where py >nul 2>&1
if not errorlevel 1 (
    py scripts\verificar_arquivos_sensiveis.py
) else (
    python scripts\verificar_arquivos_sensiveis.py
)

set "RESULTADO=%ERRORLEVEL%"
echo.
if not "%RESULTADO%"=="0" (
    echo Verificacao reprovada. Corrija os itens antes de publicar.
) else (
    echo Verificacao concluida com sucesso.
)
pause
exit /b %RESULTADO%
