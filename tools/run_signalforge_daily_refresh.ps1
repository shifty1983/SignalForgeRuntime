[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("start", "finish", "status")]
    [string]$Action,

    [string]$ThroughDate,
    [string]$FredEndDate,

    [ValidateRange(1, 40)]
    [int]$BatchSize = 40,

    [ValidateRange(1, 3650)]
    [int]$FredLookbackDays = 450,

    [ValidateRange(1, 600)]
    [int]$TimeoutSeconds = 60,

    [switch]$AllowFredRevisions,
    [switch]$SkipEod,
    [switch]$SkipFred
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

$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"

if (Test-Path -LiteralPath $VenvPython) {
    $Python = (Resolve-Path $VenvPython).Path
}
else {
    $PythonCommand = Get-Command python `
        -CommandType Application `
        -ErrorAction Stop |
        Select-Object -First 1

    $Python = $PythonCommand.Source
}

$WorkflowRoot = Join-Path `
    $RepoRoot `
    "artifacts\signalforge_daily_refresh"

$ClipboardInput = Join-Path `
    $WorkflowRoot `
    "inbox\latest_batch_export.txt"

New-Item `
    -ItemType Directory `
    -Path (Split-Path $ClipboardInput -Parent) `
    -Force |
    Out-Null

$Arguments = @(
    "-m",
    "signalforge.data.daily_refresh_cli",
    $Action,
    "--batch-size",
    [string]$BatchSize,
    "--fred-lookback-days",
    [string]$FredLookbackDays,
    "--timeout-seconds",
    [string]$TimeoutSeconds
)

if (-not [string]::IsNullOrWhiteSpace($ThroughDate)) {
    $Arguments += @(
        "--through-date",
        $ThroughDate
    )
}

if (-not [string]::IsNullOrWhiteSpace($FredEndDate)) {
    $Arguments += @(
        "--fred-end-date",
        $FredEndDate
    )
}

if ($AllowFredRevisions) {
    $Arguments += "--allow-fred-revisions"
}

if ($SkipEod) {
    $Arguments += "--skip-eod"
}

if ($SkipFred) {
    $Arguments += "--skip-fred"
}

if ($Action -eq "finish" -and -not $SkipEod) {
    $QueuePath = Join-Path `
        $RepoRoot `
        "artifacts\daily_eod_backfill\current_backfill.json"

    $BatchPending = $false

    if (Test-Path -LiteralPath $QueuePath) {
        $Queue = Get-Content `
            -LiteralPath $QueuePath `
            -Raw |
            ConvertFrom-Json

        $BatchPending = $null -ne $Queue.current_batch
    }

    if ($BatchPending) {
        $ClipboardText = Get-Clipboard -Raw

        if ([string]::IsNullOrWhiteSpace($ClipboardText)) {
            throw (
                "The clipboard is empty. Copy the full QuantConnect " +
                "batch output before running finish."
            )
        }

        foreach ($Marker in @(
            "SF_BATCH_JSONL_BEGIN",
            "SF_CHUNK_JSONL_BEGIN",
            "SF_CHUNK_JSONL_END",
            "SF_BATCH_JSONL_END"
        )) {
            if (-not $ClipboardText.Contains($Marker)) {
                throw "The clipboard is missing $Marker."
            }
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
}

Write-Host ""
Write-Host "--- SignalForge daily refresh workflow ---"
Write-Host "action:" $Action
Write-Host "EOD batch size:" $BatchSize
Write-Host "FRED rolling lookback days:" $FredLookbackDays
Write-Host "allow FRED revisions:" ([bool]$AllowFredRevisions)
Write-Host "python:" $Python

& $Python @Arguments
$ExitCode = $LASTEXITCODE

Write-Host ""
Write-Host "exit_code:" $ExitCode

if ($ExitCode -ne 0) {
    throw (
        "SignalForge daily refresh action failed: " +
        $Action
    )
}

if ($Action -eq "start" -and -not $SkipEod) {
    $QueuePath = Join-Path `
        $RepoRoot `
        "artifacts\daily_eod_backfill\current_backfill.json"

    if (Test-Path -LiteralPath $QueuePath) {
        $Queue = Get-Content `
            -LiteralPath $QueuePath `
            -Raw |
            ConvertFrom-Json

        $CurrentBatch = $Queue.current_batch

        if (
            $null -ne $CurrentBatch -and
            [string]$CurrentBatch.state -eq "research_script_ready"
        ) {
            $GeneratedScript = [string]$CurrentBatch.generated_script

            if (-not (Test-Path -LiteralPath $GeneratedScript)) {
                throw (
                    "Generated QuantConnect Research script not found: " +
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

            if (
                $ClipboardVerification.TrimEnd() -ne
                $GeneratedText.TrimEnd()
            ) {
                throw "QuantConnect script clipboard verification failed."
            }

            $RunDates = @($CurrentBatch.run_dates)

            Write-Host ""
            Write-Host "--- QuantConnect daily batch ready ---"
            Write-Host "batch id:" $CurrentBatch.batch_id
            Write-Host "trading dates:" $RunDates.Count
            Write-Host "run dates:" ($RunDates -join ", ")
            Write-Host "script:" $GeneratedScript
            Write-Host "clipboard verification: passed"
            Write-Host ""
            Write-Host (
                "Run the clipboard script in QuantConnect, copy the full " +
                "batch output, then run:"
            )
            Write-Host ".\tools\run_signalforge_daily_refresh.ps1 finish"
        }
        else {
            Write-Host ""
            Write-Host "No new QuantConnect EOD batch is required."
        }
    }
}

if ($Action -eq "finish") {
    Write-Host ""
    Write-Host "Daily refresh finish completed."

    if (-not $AllowFredRevisions) {
        Write-Host (
            "If status reports FRED revision approval required, rerun " +
            "finish with -AllowFredRevisions after review."
        )
    }
}

Write-Host ""
Write-Host "SignalForge daily refresh action completed."
