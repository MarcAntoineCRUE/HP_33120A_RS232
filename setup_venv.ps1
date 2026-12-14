# Creates the virtual environment and installs the dependencies.
# Usage (PowerShell, from this folder):  .\setup_venv.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating virtual environment (.venv)..."
    py -3 -m venv .venv
}
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
Write-Host ""
Write-Host "Done. Start the application with:  .\run.bat   or   .\.venv\Scripts\python.exe main.py"
