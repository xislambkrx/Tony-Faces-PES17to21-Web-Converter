@echo off
setlocal
cd /d "%~dp0"
if exist "dist\Face Generator\Face Generator.updated.exe" (
    set "PES_FACE_HOME=%~dp0.local"
    powershell -NoProfile -Command "try { [IO.File]::Replace((Resolve-Path -LiteralPath 'dist\Face Generator\Face Generator.updated.exe').Path,(Resolve-Path -LiteralPath 'dist\Face Generator\Face Generator.exe').Path,[NullString]::Value) } catch { exit 1 }"
    if exist "dist\Face Generator\Face Generator.updated.exe" (
        start "" "dist\Face Generator\Face Generator.updated.exe"
        exit /b 0
    )
)
if exist "dist\Face Generator\Face Generator.exe" (
    set "PES_FACE_HOME=%~dp0.local"
    start "" "dist\Face Generator\Face Generator.exe"
    exit /b 0
)
if not exist ".venv\Scripts\pythonw.exe" goto setup
".venv\Scripts\python.exe" -c "import mediapipe, scipy, PySide6.QtOpenGLWidgets, OpenGL" >nul 2>&1
if not errorlevel 1 goto run
:setup
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1"
if errorlevel 1 (
    pause
    exit /b 1
)
:run
start "" ".venv\Scripts\pythonw.exe" "%~dp0app.py"

