@echo off
cd /d "%~dp0"
if exist .venv\nh-photo-ready goto run
where py >nul 2>nul
if errorlevel 1 (python -m venv .venv) else (py -3 -m venv .venv)
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
type nul > .venv\nh-photo-ready
:run
.venv\Scripts\python.exe viewer.py
:failed
pause
