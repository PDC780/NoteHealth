@echo off
cd /d "%~dp0"
if exist .venv\nh-wifi-ready goto run
where py >nul 2>nul
if errorlevel 1 (python -m venv .venv) else (py -3 -m venv .venv)
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install -r wifi.txt
if errorlevel 1 goto failed
type nul > .venv\nh-wifi-ready
:run
.venv\Scripts\python.exe viewer.py
:failed
pause
