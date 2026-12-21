$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot)
$runtimePath = Join-Path (Get-Location) '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $runtimePath)) {
    $python = Get-Command python -ErrorAction SilentlyContinue
    $valid = $false
    if ($python) {
        $valid = ((& $python.Source -c 'import sys,struct; print(int(sys.version_info[:2]==(3,13) and struct.calcsize("P")==8))') -eq '1')
    }
    if (!$valid) {
        & winget install --id Python.Python.3.13 --exact --scope user --silent --accept-source-agreements --accept-package-agreements
        $interpreter = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python313\python.exe'
        if (!(Test-Path -LiteralPath $interpreter)) { throw 'Install 64-bit CPython 3.13 or use the Windows distribution.' }
    } else { $interpreter = $python.Source }
    & $interpreter -m venv .venv
    if ($LASTEXITCODE) { throw 'Could not create the application environment.' }
}
& $runtimePath -m pip install --disable-pip-version-check -r requirements.lock
if ($LASTEXITCODE) { throw 'Dependency installation failed.' }

