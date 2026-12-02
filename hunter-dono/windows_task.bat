@echo off
REM =====================================================
REM ELEVVO HUNTER X - Agendamento Windows (08:00 diario)
REM =====================================================

set PYTHON_PATH=python
set SCRIPT_PATH=%~dp0data\main_v5.py
set TASK_NAME=ElevvoHunterX

echo.
echo   ELEVVO HUNTER X - Configurando tarefa agendada
echo   Script: %SCRIPT_PATH%
echo   Horario: 08:00 todos os dias
echo.

schtasks /create /tn "%TASK_NAME%" /tr "\"%PYTHON_PATH%\" \"%SCRIPT_PATH%\"" /sc daily /st 08:00 /f

if %errorlevel% equ 0 (
    echo.
    echo   Tarefa criada com sucesso!
    echo   Para verificar: schtasks /query /tn "%TASK_NAME%"
    echo   Para remover:   schtasks /delete /tn "%TASK_NAME%" /f
) else (
    echo.
    echo   ERRO: Execute este .bat como Administrador.
)

pause
