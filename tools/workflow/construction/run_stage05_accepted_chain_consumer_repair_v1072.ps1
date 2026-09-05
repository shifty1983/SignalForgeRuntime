$ErrorActionPreference = "Stop"

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Installer = Join-Path $PSScriptRoot "install_stage05_accepted_chain_consumer_repair_v1072.py"
$Generated = Join-Path $PSScriptRoot "run_stage05_construction_preflight_v1072.py"
$Src = Join-Path $Repo "src"
$VenvPython = Join-Path $Repo ".venv\Scripts\python.exe"
$ShardRoot = Join-Path $Repo "artifacts\current_run\05_stage05_accepted_chain_shards_v1072"

$Python = if (Test-Path -LiteralPath $VenvPython) {
    $VenvPython
} else {
    (Get-Command python -ErrorAction Stop).Source
}

$OldPythonPath = $env:PYTHONPATH
$OldShardRoot = $env:SF_STAGE05_ACCEPTED_CHAIN_SHARD_ROOT
$OldLocation = Get-Location

try {
    $env:PYTHONPATH = if ([string]::IsNullOrWhiteSpace($OldPythonPath)) {
        $Src
    } else {
        "$Src;$OldPythonPath"
    }

    $env:SF_STAGE05_ACCEPTED_CHAIN_SHARD_ROOT = $ShardRoot
    Set-Location -LiteralPath $Repo

    & $Python -u $Installer --repo $Repo

    if ($LASTEXITCODE -ne 0) {
        throw "Stage 05 accepted-chain consumer repair installation failed with exit code $LASTEXITCODE"
    }

    if (-not (Test-Path -LiteralPath $Generated)) {
        throw "Generated Stage 05 v1072 runner missing: $Generated"
    }

    Write-Host ""
    Write-Host "--- run Stage 05 accepted-chain consumer preflight v1.0.72 ---"
    Write-Host "repository root:      $Repo"
    Write-Host "python:               $Python"
    Write-Host "PYTHONPATH prepend:   $Src"
    Write-Host "accepted chain shards:$ShardRoot"
    Write-Host "Stage 04 mutation:    none"
    Write-Host "registry mutation:    none"
    Write-Host "tracker mutation:     none"
    Write-Host ""

    & $Python -u $Generated --repo $Repo

    if ($LASTEXITCODE -ne 0) {
        throw "Stage 05 Construction preflight v1.0.72 failed with exit code $LASTEXITCODE"
    }
}
finally {
    Set-Location -LiteralPath $OldLocation

    if ($null -eq $OldPythonPath) {
        Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
    } else {
        $env:PYTHONPATH = $OldPythonPath
    }

    if ($null -eq $OldShardRoot) {
        Remove-Item Env:SF_STAGE05_ACCEPTED_CHAIN_SHARD_ROOT -ErrorAction SilentlyContinue
    } else {
        $env:SF_STAGE05_ACCEPTED_CHAIN_SHARD_ROOT = $OldShardRoot
    }
}
