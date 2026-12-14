@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -File "%~dp0Start-PhotoAI.ps1" %*
if errorlevel 1 (
    echo NoteHealth could not start. See PHOTO-AI.md.
    pause
    exit /b 1
)
