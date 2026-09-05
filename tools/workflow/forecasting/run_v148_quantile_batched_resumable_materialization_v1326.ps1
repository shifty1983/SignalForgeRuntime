$ErrorActionPreference = "Stop"

param(
    [int]$MaxDates = 1
)

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$Runner = Join-Path $PSScriptRoot "run_v148_quantile_batched_resumable_materialization_v1326.py"
$Src = Join-Path $Repo "src"
$VenvPython = Join-Path $Repo ".venv\Scripts\python.exe"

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

    & $Python -u $Runner --repo $Repo --max-dates $MaxDates

    if ($LASTEXITCODE -ne 0) {
        throw "v1.4.8 quantile-batched resumable materialization adapter v1.0.326 failed with exit code $LASTEXITCODE"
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
