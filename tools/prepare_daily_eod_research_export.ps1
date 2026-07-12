param(
    [Parameter(Mandatory = $true)]
    [datetime]$RunDate
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot

Push-Location $RepoRoot

try {
    $VenvPython = Join-Path `
        $RepoRoot `
        ".venv\Scripts\python.exe"

    if (
        Test-Path `
            -LiteralPath $VenvPython `
            -PathType Leaf
    ) {
        $Python = (
            Resolve-Path `
                -LiteralPath $VenvPython
        ).Path
    }
    else {
        $PythonCommand = Get-Command `
            python `
            -CommandType Application `
            -ErrorAction Stop |
            Select-Object -First 1

        $Python = $PythonCommand.Source
    }

    if (-not $Python) {
        throw "A usable Python executable was not found."
    }

    $DateText = $RunDate.ToString(
        "yyyy-MM-dd"
    )

    $GeneratedDir = Join-Path `
        $RepoRoot `
        "artifacts\daily_eod_refresh\generated"

    New-Item `
        -ItemType Directory `
        -Path $GeneratedDir `
        -Force |
        Out-Null

    $OutputScript = Join-Path `
        $GeneratedDir `
        "latest_research_export.py"

    $Manifest = Join-Path `
        $GeneratedDir `
        "latest_generation_manifest.json"

    $GeneratorArgs = @(
        "tools\quantconnect\generate_signalforge_daily_eod_research_export.py"
        "--template"
        "tools\quantconnect\signalforge_daily_eod_research_export_combined.py"
        "--universe-yaml"
        "config\universes.yaml"
        "--run-date"
        $DateText
        "--output-script"
        $OutputScript
        "--manifest"
        $Manifest
    )

    & $Python @GeneratorArgs

    $GenerateExitCode = $LASTEXITCODE

    if ($GenerateExitCode -ne 0) {
        throw "Research exporter generation failed for $DateText with exit code $GenerateExitCode."
    }

    $CompileArgs = @(
        "-m"
        "py_compile"
        $OutputScript
    )

    & $Python @CompileArgs

    $CompileExitCode = $LASTEXITCODE

    if ($CompileExitCode -ne 0) {
        throw "Generated Research exporter failed compilation with exit code $CompileExitCode."
    }

    $Source = [System.IO.File]::ReadAllText(
        $OutputScript
    )

    if ($Source.Length -gt 128000) {
        throw "Generated Research script exceeds 128,000 characters."
    }

    if (-not $Source.Contains($DateText)) {
        throw "Generated Research script does not contain run date $DateText."
    }

    if (
        $Source.Contains(
            "quantconnect_option_chain_spot_fallback"
        )
    ) {
        throw "Generated Research script contains the prohibited option-chain spot fallback."
    }

    $PrimaryQuantBookCount = @(
        Select-String `
            -Path $OutputScript `
            -Pattern '^\s*qb\s*=\s*make_quantbook_for_date'
    ).Count

    $HistoryQuantBookCount = @(
        Select-String `
            -Path $OutputScript `
            -Pattern '^\s*underlying_history_qb\s*=\s*make_quantbook_for_date'
    ).Count

    $HistoryParameterCount = @(
        Select-String `
            -Path $OutputScript `
            -Pattern '^\s*history_qb:\s*QuantBook,\s*$'
    ).Count

    if ($PrimaryQuantBookCount -ne 1) {
        throw "Expected one primary QuantBook factory assignment; found $PrimaryQuantBookCount."
    }

    if ($HistoryQuantBookCount -ne 1) {
        throw "Expected one shared history QuantBook factory assignment; found $HistoryQuantBookCount."
    }

    if ($HistoryParameterCount -ne 1) {
        throw "Expected one explicit history_qb parameter; found $HistoryParameterCount."
    }

    Set-Clipboard -Value $Source

    Write-Host ""
    Write-Host "--- QuantConnect exporter ready ---"
    Write-Host "run date:" $DateText
    Write-Host "script:" $OutputScript
    Write-Host "manifest:" $Manifest
    Write-Host "characters:" $Source.Length
    Write-Host "primary QuantBooks:" $PrimaryQuantBookCount
    Write-Host "history QuantBooks:" $HistoryQuantBookCount
    Write-Host "history parameters:" $HistoryParameterCount
    Write-Host "clipboard: updated"
    Write-Host ""
    Write-Host "Paste the clipboard into the QuantConnect Research cell."
}
finally {
    Pop-Location
}
