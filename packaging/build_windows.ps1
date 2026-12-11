<#
.SYNOPSIS
  Baut PM-Control als Windows-Anwendung (PyInstaller, Ordner mit exe) und packt das Release-ZIP.

.DESCRIPTION
  Derselbe Ablauf lokal und in GitHub Actions (release.yml, ci.yml):
    1. frische venv .venv-build (Python 3.12) mit den festen Abhängigkeiten aus packaging\requirements.txt
    2. Tests (pytest, Oberfläche offscreen), außer mit -OhneTests
    3. PyInstaller mit packaging\pm_control.spec  ->  dist\PM-Control-X.Y.Z\PM-Control.exe
    4. Selbsttest der fertigen exe  ->  dist\selbsttest.txt (muss "Ergebnis: OK" enthalten)
    5. ZIP und Prüfsummen  ->  dist\PM-Control-X.Y.Z-win64.zip, dist\SHA256SUMS.txt
  Voraussetzung: uv (https://docs.astral.sh/uv/), Internet für die Pakete.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
  powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1 -Tag v0.1.0
#>
param(
  [string]$Tag = "",
  [switch]$OhneTests
)
$ErrorActionPreference = "Stop"
$PyInstallerVersion = "6.22.3"   # geprüft 2026-12-09 (PyPI); Erhöhung nur mit Selbsttest
Set-Location (Split-Path $PSScriptRoot -Parent)

function Pruefe($was) { if ($LASTEXITCODE -ne 0) { throw "$was fehlgeschlagen (Exitcode $LASTEXITCODE)" } }

if (Test-Path .venv-build) { Remove-Item -Recurse -Force .venv-build }
uv venv .venv-build --python 3.12; Pruefe "uv venv"
$py = (Resolve-Path ".venv-build\Scripts\python.exe").Path

$Version = & $py packaging\release_werkzeug.py version; Pruefe "Version lesen"
if ($Tag) { & $py packaging\release_werkzeug.py pruefen --tag $Tag; Pruefe "Tag prüfen" }
Write-Host "PM-Control $Version bauen"

uv pip install --python $py -r packaging\requirements.txt; Pruefe "Abhängigkeiten"
uv pip install --python $py --no-deps .; Pruefe "PM-Control installieren"
uv pip install --python $py "pyinstaller==$PyInstallerVersion"; Pruefe "PyInstaller"

if (-not $OhneTests) {
  uv pip install --python $py pytest pytest-qt; Pruefe "Testpakete"
  $env:QT_QPA_PLATFORM = "offscreen"
  & $py -m pytest -q tests; Pruefe "Tests"
  Remove-Item Env:QT_QPA_PLATFORM
}

Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue
& $py -m PyInstaller packaging\pm_control.spec --noconfirm --clean --distpath dist --workpath build
Pruefe "PyInstaller"

$exe = "dist\PM-Control-$Version\PM-Control.exe"
$ergebnis = Join-Path (Resolve-Path dist).Path "selbsttest.txt"
$p = Start-Process -FilePath $exe -ArgumentList "--selbsttest", "--ergebnis", "`"$ergebnis`"" -Wait -PassThru
if (Test-Path $ergebnis) { Get-Content $ergebnis }
if ($p.ExitCode -ne 0) { throw "Selbsttest der exe fehlgeschlagen (Exitcode $($p.ExitCode))" }

& $py packaging\release_werkzeug.py zip --dist dist; Pruefe "ZIP"
Get-Content dist\SHA256SUMS.txt
Write-Host "Fertig: dist\PM-Control-$Version-win64.zip"
