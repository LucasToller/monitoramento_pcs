@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0remover_tarefa_windows.ps1"
set "EXIT_CODE=%ERRORLEVEL%"
pause
exit /b %EXIT_CODE%