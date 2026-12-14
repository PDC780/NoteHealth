@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if exist "%PY%" goto install
py -3 -m venv .venv
if exist "%PY%" goto install
if exist "C:\Stepik\python.exe" "C:\Stepik\python.exe" -m venv .venv
if not exist "%PY%" python -m venv .venv
if not exist "%PY%" goto failed
:install
"%PY%" -c "import fastapi,uvicorn,multipart,PIL,numpy,sklearn,psutil,websockets,qrcode,pillow_heif,zeroconf,requests,dotenv" >nul 2>nul
if not errorlevel 1 goto ready
"%PY%" -m pip install --prefer-binary -r requirements.txt
if errorlevel 1 goto failed
:ready
if not exist ".smart-attempted" (
    "%PY%" -m laptop_eval.smartctl_setup
    echo SMART setup attempted>.smart-attempted
)
if /I "%~1"=="hardware" goto basic
echo Preparing local photo analysis. First download: 1.6 GB.
"%PY%" setup_vision.py
if errorlevel 1 goto basic
if /I "%~1"=="check" goto check
"%PY%" run_vision.py
if not errorlevel 1 exit /b 0
:basic
if /I "%~1"=="check" exit /b 1
echo Starting without Qwen. Check demo\README.md for photo setup.
"%PY%" launch.py
if not errorlevel 1 exit /b 0
goto failed
:check
"%PY%" run_vision.py --smoke
exit /b %errorlevel%
:failed
echo NoteHealth could not start. See the error above.
pause
exit /b 1
