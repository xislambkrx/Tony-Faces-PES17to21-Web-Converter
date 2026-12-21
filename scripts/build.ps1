$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot)
$python = Join-Path (Get-Location) '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) { & "$PSScriptRoot\setup.ps1" }
& $python -m PyInstaller --noconfirm 'Face Generator.spec'
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $python scripts/release_notices.py
exit $LASTEXITCODE

