@echo off
REM Baixa o historico intradiario do MT5 (so leitura, nao envia ordens).
REM Usado pelo Agendador de Tarefas do Windows. Veja docs/guias/08-historico-mt5.md
cd /d "%~dp0..\.."
if not exist logs mkdir logs
".venv\Scripts\python.exe" -m executor.corretoras.historico_mt5 >> logs\historico_mt5_agendado.log 2>&1
