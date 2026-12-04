@echo off
REM Starts the DDQ RAG Assistant on http://127.0.0.1:7860
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    echo Set up the environment first:  python -m venv .venv  then  .venv\Scripts\pip install -r requirements.txt
    pause
    exit /b 1
)
.venv\Scripts\python.exe -X utf8 app.py
pause
