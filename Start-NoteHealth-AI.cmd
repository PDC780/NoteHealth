@echo off
setlocal
cd /d "%~dp0NoteHealth" || exit /b 1
set "PYTHONUTF8=1"
set "UV_CACHE_DIR=%CD%\.vision-runtime\uv-cache"
set "UV_PYTHON_INSTALL_DIR=%CD%\.vision-runtime\python"
set "UV_SYSTEM_CERTS=1"
set "UV_EXE=.vision-runtime\tools\uv.exe"
set "AI_PYTHON=.venv-photo\Scripts\python.exe"
if exist "%UV_EXE%" goto verify
echo Preparing NoteHealth for Windows x64. First setup downloads Python, packages and up to 1.84 GB of models.
if not exist ".vision-runtime\tools" mkdir ".vision-runtime\tools"
curl.exe --silent --show-error --fail --location --retry 3 --output ".vision-runtime\tools\uv.zip" "https://github.com/astral-sh/uv/releases/download/0.13.13/uv-x86_64-pc-windows-msvc.zip"
if errorlevel 1 goto failed
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $hash=[BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([IO.File]::ReadAllBytes('.vision-runtime\tools\uv.zip'))).Replace('-',''); if ($hash -ne 'B656D0FEE47BFAC6D2656743C74131B248AAADCFA7359FA0B0C05B07D8ED576A') {throw 'Invalid uv archive'}"
if errorlevel 1 goto failed
tar.exe -xf ".vision-runtime\tools\uv.zip" -C ".vision-runtime\tools" uv.exe
if errorlevel 1 goto failed
:verify
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $hash=[BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash([IO.File]::ReadAllBytes($env:UV_EXE))).Replace('-',''); if ($hash -ne '4A12FCDD93F9502EE58F5919C4492C70CEEFF9380990F5A8EB296837AFA2DEFD') {throw 'Invalid uv executable'}"
if errorlevel 1 goto failed
:runtime
if exist "%AI_PYTHON%" goto start
"%UV_EXE%" venv --no-project --managed-python --python 3.12 --seed .venv-photo
if errorlevel 1 goto failed
:start
"%AI_PYTHON%" -u start_photo_ai.py %*
if not errorlevel 1 exit /b 0
:failed
echo Setup or launch failed. See NoteHealth\PHOTO-AI.md.
if /I not "%~1"=="-Check" pause
exit /b 1
