[CmdletBinding()]
param(
    [Parameter(
        Mandatory = $true,
        Position = 0
    )]
    [ValidateSet(
        "init",
        "generate",
        "next",
        "ingest",
        "retry",
        "status"
    )]
    [string]$Action,

    [string]$StartDate,

    [string]$EndDate,

    [ValidateRange(1, 40)]
    [int]$BatchSize = 10,

    [string[]]$ExcludeDate = @(),

    [string[]]$Dates = @(),

    [string]$ThroughDate,

    [ValidateRange(1, 40)]
    [int]$TradingDays,

    [switch]$Force
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RepoRoot = (
    Resolve-Path (
        Join-Path $PSScriptRoot ".."
    )
).Path

Set-Location $RepoRoot
$env:PYTHONPATH = "src"

$VenvPython = Join-Path `
    $RepoRoot `
    ".venv\Scripts\python.exe"

if (Test-Path -LiteralPath $VenvPython) {
    $Python = (
        Resolve-Path $VenvPython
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

$BackfillRoot = Join-Path `
    $RepoRoot `
    "artifacts\daily_eod_backfill"

$QueuePath = Join-Path `
    $BackfillRoot `
    "current_backfill.json"

$ClipboardInput = Join-Path `
    $BackfillRoot `
    "inbox\latest_batch_export.txt"

New-Item `
    -ItemType Directory `
    -Path (Split-Path $ClipboardInput -Parent) `
    -Force |
    Out-Null

$Arguments = @(
    "-m",
    "signalforge.data.daily_eod_backfill_cli",
    $Action,
    "--batch-size",
    [string]$BatchSize
)

if ($Action -eq "init") {
    if ([string]::IsNullOrWhiteSpace($StartDate)) {
        throw "init requires -StartDate."
    }

    if ([string]::IsNullOrWhiteSpace($EndDate)) {
        throw "init requires -EndDate."
    }

    $Arguments += @(
        "--start-date",
        $StartDate,
        "--end-date",
        $EndDate
    )

    foreach ($DateValue in $ExcludeDate) {
        $Arguments += @(
            "--exclude-date",
            $DateValue
        )
    }

    if ($Force) {
        $Arguments += "--force"
    }
}

if (($Action -eq "generate") -or ($Action -eq "next")) {
    foreach ($DateValue in $Dates) {
        $Arguments += @(
            "--date",
            $DateValue
        )
    }

    if (-not [string]::IsNullOrWhiteSpace($ThroughDate)) {
        $Arguments += @(
            "--through-date",
            $ThroughDate
        )
    }

    if ($PSBoundParameters.ContainsKey("TradingDays")) {
        $Arguments += @(
            "--trading-days",
            [string]$TradingDays
        )
    }
}

if ($Action -eq "ingest") {
    $ClipboardText = Get-Clipboard -Raw

    if ([string]::IsNullOrWhiteSpace($ClipboardText)) {
        throw (
            "The clipboard is empty. Copy the full QuantConnect " +
            "batch output first."
        )
    }

    if (-not $ClipboardText.Contains("SF_BATCH_JSONL_BEGIN")) {
        throw "The clipboard is missing SF_BATCH_JSONL_BEGIN."
    }

    if (-not $ClipboardText.Contains("SF_BATCH_JSONL_END")) {
        throw "The clipboard is missing SF_BATCH_JSONL_END."
    }

    if (-not $ClipboardText.Contains("SF_CHUNK_JSONL_BEGIN")) {
        throw "The clipboard contains no daily transport blocks."
    }

    Set-Content `
        -LiteralPath $ClipboardInput `
        -Value $ClipboardText `
        -Encoding UTF8

    $Arguments += @(
        "--clipboard-file",
        $ClipboardInput
    )

    Write-Host ""
    Write-Host "Saved QuantConnect batch output:"
    Write-Host $ClipboardInput
}

Write-Host ""
Write-Host "--- daily EOD optimized multi-date backfill ---"
Write-Host "action:" $Action
Write-Host "configured batch size:" $BatchSize
Write-Host "maximum batch size: 40"
Write-Host "python:" $Python

& $Python @Arguments
$BackfillExitCode = $LASTEXITCODE

Write-Host ""
Write-Host "exit_code:" $BackfillExitCode

if ($BackfillExitCode -ne 0) {
    throw (
        "Daily EOD optimized multi-date backfill action failed: " +
        $Action
    )
}

$ClipboardActions = @(
    "init",
    "generate",
    "next",
    "retry"
)

if (($ClipboardActions -contains $Action) -and (Test-Path -LiteralPath $QueuePath)) {
    $Queue = Get-Content `
        -LiteralPath $QueuePath `
        -Raw |
        ConvertFrom-Json

    $CurrentBatch = $Queue.current_batch

    if (($null -ne $CurrentBatch) -and ([string]$CurrentBatch.state -eq "research_script_ready")) {
        $GeneratedScript = [string]$CurrentBatch.generated_script

        if (-not (Test-Path -LiteralPath $GeneratedScript)) {
            throw (
                "Generated multi-date Research script was not found: " +
                $GeneratedScript
            )
        }

        $GeneratedText = Get-Content `
            -LiteralPath $GeneratedScript `
            -Raw `
            -Encoding UTF8

        if (-not $GeneratedText.Contains("SF_BATCH_JSONL_BEGIN")) {
            throw (
                "Generated Research script is missing " +
                "SF_BATCH_JSONL_BEGIN."
            )
        }

        Set-Clipboard -Value $GeneratedText
        $ClipboardVerification = Get-Clipboard -Raw

        if ($ClipboardVerification.TrimEnd() -ne $GeneratedText.TrimEnd()) {
            throw (
                "Clipboard verification failed for the generated " +
                "range script."
            )
        }

        $RunDates = @(
            $CurrentBatch.run_dates
        )

        Write-Host ""
        Write-Host "--- QuantConnect range script ready ---"
        Write-Host "batch id:" $CurrentBatch.batch_id
        Write-Host "trading dates:" $RunDates.Count
        Write-Host "run dates:" ($RunDates -join ", ")
        Write-Host "script:" $GeneratedScript
        Write-Host "clipboard verification: passed"
    }
    elseif ([string]$Queue.state -eq "backfill_complete") {
        Write-Host ""
        Write-Host "Backfill complete. No Research script was copied."
    }
}

if ($Action -eq "ingest") {
    Write-Host ""
    Write-Host (
        "Batch ingestion completed. Use generate with -ThroughDate, " +
        "-TradingDays, or -Dates to choose the next batch."
    )
}

Write-Host ""
Write-Host "Daily EOD optimized multi-date backfill action completed."
