@echo off
rem Starts the HP 33120A controller with the project's virtual environment.
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Virtual environment missing: run setup_venv.ps1 first.
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" main.py
