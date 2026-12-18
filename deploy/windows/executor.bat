@echo off
REM Executor diario do swing (conta DEMO). Usado pelo Agendador de Tarefas do Windows.
REM Veja docs/guias/11-executor-demo.md
cd /d "%~dp0..\.."
if not exist logs mkdir logs
REM Saida em UTF-8 (emojis) mesmo indo para o arquivo de registro
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
".venv\Scripts\python.exe" -m executor.diario >> logs\executor_agendado.log 2>&1
