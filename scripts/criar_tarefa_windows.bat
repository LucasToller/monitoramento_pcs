@echo off
setlocal
cd /d "%~dp0.."
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0criar_tarefa_windows.ps1" -ProjectPath "%CD%"
set "EXIT_CODE=%ERRORLEVEL%"
pause
exit /b %EXIT_CODE%