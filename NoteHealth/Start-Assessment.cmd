@echo off
cd /d "%~dp0"
if exist .venv\Scripts\python.exe goto install
where py >nul 2>nul
if errorlevel 1 (python -m venv .venv) else (py -3 -m venv .venv)
if errorlevel 1 goto failed
:install
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo Open http://127.0.0.1:8000/valuation after startup. Ctrl+C to stop.
set "NH_ENV_ARGS="
if exist .env set "NH_ENV_ARGS=--env-file .env"
.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000 %NH_ENV_ARGS%
:failed
pause
