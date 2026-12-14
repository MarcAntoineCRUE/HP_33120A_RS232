<#
.SYNOPSIS
    Builds the optimized native executable (Nuitka) and the per-user installer (Inno Setup).

.DESCRIPTION
    1. Generates build\app.ico
    2. Compiles main.py to C with Nuitka (MSVC, link-time optimization, deployment mode,
       no asserts / docstrings / site), standalone folder in build\main.dist
    3. Packs it into dist\HP33120A_Controller_Setup_<version>.exe, which installs into
       %LOCALAPPDATA%\Programs\HP 33120A Controller without administrator rights.

.EXAMPLE
    .\build.ps1                 # full build
    .\build.ps1 -SkipInstaller  # executable only
    .\build.ps1 -Clean          # delete build\ first (slow, full recompilation)
#>
param(
    [switch]$SkipInstaller,
    [switch]$Clean
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Virtual environment missing: run .\setup_venv.ps1 first." }

$version = (Select-String -Path "hp33120a\__init__.py" -Pattern '__version__ = "([^"]+)"').Matches[0].Groups[1].Value
$numericVersion = (($version -split '[^0-9]+' | Where-Object { $_ }) + @("0", "0", "0", "0"))[0..3] -join "."
Write-Host "== HP 33120A Controller $version ==" -ForegroundColor Cyan

if ($Clean -and (Test-Path build)) { Remove-Item -Recurse -Force build }
New-Item -ItemType Directory -Force build, dist | Out-Null

# ---------------------------------------------------------------- 1. icon
& $python packaging\make_icon.py build\app.ico
if ($LASTEXITCODE) { throw "Icon generation failed" }

# ---------------------------------------------------------------- 2. Nuitka
# Nuitka needs MSVC for Python 3.13+ (MinGW64 is not supported, Zig fails to link).
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
if (Test-Path $vswhere) {
    $complete = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property isComplete
    if ($complete -ne "1") {
        throw ("No complete Visual Studio C++ installation found. If the Visual Studio Installer is " +
               "running an update, let it finish (or repair it), then run this script again.")
    }
}
$pyside = & $python -c "import os, PySide6; print(os.path.dirname(PySide6.__file__))"
$nuitkaArgs = @(
    "-m", "nuitka", "main.py",
    "--mode=standalone",                      # folder build: fastest start-up, no unpacking
    "--msvc=latest",
    "--lto=yes",                              # link-time optimization
    "--deployment",                           # no debugging helpers in the binary
    "--python-flag=no_site",
    "--python-flag=no_asserts",
    "--python-flag=no_docstrings",
    "--python-flag=no_warnings",
    "--python-flag=isolated",
    "--python-flag=safe_path",
    "--enable-plugin=pyside6",
    "--include-package=hp33120a",
    "--include-package-data=hp33120a",        # translations (json) and svg assets
    "--include-data-files=$pyside\translations\qtbase_fr.qm=PySide6\translations\qtbase_fr.qm",
    "--nofollow-import-to=pytest,_pytest,tests,pyvisa_py,unittest,doctest,pydoc,tkinter,setuptools,pip",
    "--windows-console-mode=disable",
    "--windows-icon-from-ico=build\app.ico",
    "--product-name=HP 33120A Controller",
    "--file-description=HP 33120A function generator controller",
    "--product-version=$numericVersion",
    "--file-version=$numericVersion",
    "--output-dir=build",
    "--output-filename=HP33120A.exe",
    "--assume-yes-for-downloads",
    "--report=build\compilation-report.xml"
)
& $python @nuitkaArgs
if ($LASTEXITCODE) { throw "Nuitka compilation failed" }

$exe = "build\main.dist\HP33120A.exe"
if (-not (Test-Path $exe)) { throw "Executable not found: $exe" }
$size = (Get-ChildItem build\main.dist -Recurse | Measure-Object Length -Sum).Sum / 1MB
Write-Host ("Executable: {0}  (folder {1:N1} MB)" -f $exe, $size) -ForegroundColor Green

# ---------------------------------------------------------------- 3. installer
if ($SkipInstaller) { return }
$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 not found (winget install JRSoftware.InnoSetup)" }

& $iscc /Qp "/DAppVersion=$version" "/DDistDir=$PSScriptRoot\build\main.dist" `
    "/DIconFile=$PSScriptRoot\build\app.ico" "/DOutputDir=$PSScriptRoot\dist" packaging\installer.iss
if ($LASTEXITCODE) { throw "Inno Setup compilation failed" }
Write-Host "Installer: dist\HP33120A_Controller_Setup_$version.exe" -ForegroundColor Green
