$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $Repo "tools\workflow\construction\run_stage05_construction_preflight_v1069.py"
$Src = Join-Path $Repo "src"
$PackageRoot = Join-Path $Src "signalforge"
$VenvPython = Join-Path $Repo ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $Runner)) {
    throw "Missing accepted Stage 05 v1069 runner: $Runner"
}

if (-not (Test-Path -LiteralPath $PackageRoot)) {
    throw "Missing SignalForge source package root: $PackageRoot"
}

$Python = if (Test-Path -LiteralPath $VenvPython) {
    $VenvPython
} else {
    (Get-Command python -ErrorAction Stop).Source
}

$OldPythonPath = $env:PYTHONPATH
$OldLocation = Get-Location

try {
    $env:PYTHONPATH = if ([string]::IsNullOrWhiteSpace($OldPythonPath)) {
        $Src
    } else {
        "$Src;$OldPythonPath"
    }

    Set-Location -LiteralPath $Repo

    Write-Host "--- run Stage 05 strategy-registry binding repair v1.0.70 ---"
    Write-Host "repository root:     $Repo"
    Write-Host "accepted runner:     $Runner"
    Write-Host "python:              $Python"
    Write-Host "PYTHONPATH prepend:  $Src"
    Write-Host "registry mutation:   none"
    Write-Host "Stage 04 mutation:   none"
    Write-Host "tracker mutation:    none"
    Write-Host "binding logic:       unchanged from v1069"
    Write-Host ""

    & $Python -c "import signalforge; import signalforge.engines.construction.contracts_v1522; print('SignalForge import preflight: OK')"

    if ($LASTEXITCODE -ne 0) {
        throw "SignalForge import preflight failed with exit code $LASTEXITCODE"
    }

    & $Python -u $Runner --repo $Repo

    if ($LASTEXITCODE -ne 0) {
        throw "Stage 05 Construction preflight v1.0.70 failed with exit code $LASTEXITCODE"
    }
}
finally {
    Set-Location -LiteralPath $OldLocation

    if ($null -eq $OldPythonPath) {
        Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
    } else {
        $env:PYTHONPATH = $OldPythonPath
    }
}
