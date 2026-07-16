[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet("start", "finish", "status")]
    [string]$Action,

    [string]$ThroughDate,
    [string]$FredEndDate,

    [ValidateRange(1, 1)]
    [int]$BatchSize = 1,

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
            [string]$CurrentBatch.state -eq "backtest_research_ready"
        ) {
            $BacktestScript = [string]$CurrentBatch.backtest_script
            $ExpandedBacktestScript = [string]$CurrentBatch.expanded_backtest_script
            $ResearchScript = [string]$CurrentBatch.research_script
            $GenerationManifest = [string]$CurrentBatch.generation_manifest

            foreach ($Path in @(
                $BacktestScript,
                $ExpandedBacktestScript,
                $ResearchScript,
                $GenerationManifest
            )) {
                if (-not (Test-Path -LiteralPath $Path)) {
                    throw "Generated daily export file not found: $Path"
                }
            }

            $Manifest = Get-Content `
                -LiteralPath $GenerationManifest `
                -Raw |
                ConvertFrom-Json

            if ($Manifest.is_ready -ne $true) {
                throw "Backtest/Research generation manifest is not ready."
            }

            $ExpectedProfile = "eod_hourly_chain_close_window_quotes_v2_structural_surface"
            $AcquisitionProfile = $Manifest.acquisition_profile

            if ($null -eq $AcquisitionProfile) {
                throw "Generation manifest is missing acquisition_profile."
            }

            if (
                [string]$AcquisitionProfile.profile_version -ne
                $ExpectedProfile
            ) {
                throw (
                    "Generated package is not the production EOD snapshot " +
                    "exporter. expected=" + $ExpectedProfile +
                    ", observed=" +
                    [string]$AcquisitionProfile.profile_version
                )
            }

            if (
                [string]$AcquisitionProfile.underlying_resolution -ne
                "daily" -or
                [string]$AcquisitionProfile.option_chain_resolution -ne
                "hour" -or
                [string]$AcquisitionProfile.exact_quote_window -ne
                "15:00-16:01"
            ) {
                throw "Generated package acquisition settings are unexpected."
            }

            if ([int64]$Manifest.backtest_bytes -ge 40000) {
                throw (
                    "Generated backtest clipboard script exceeds the " +
                    "QuantConnect 40,000-byte cloud editor limit."
                )
            }

            $BacktestText = Get-Content `
                -LiteralPath $BacktestScript `
                -Raw `
                -Encoding UTF8

            if (
                -not $BacktestText.Contains(
                    "exec(gzip.decompress(base64.b64decode("
                )
            ) {
                throw (
                    "Generated backtest is missing the compact " +
                    "self-extracting bootstrap."
                )
            }

            $ResearchText = Get-Content `
                -LiteralPath $ResearchScript `
                -Raw `
                -Encoding UTF8

            foreach ($Marker in @(
                "SF_BATCH_JSONL_BEGIN",
                "SF_CHUNK_JSONL_BEGIN",
                "SF_CHUNK_JSONL_END",
                "SF_BATCH_JSONL_END"
            )) {
                if (-not $ResearchText.Contains($Marker)) {
                    throw "Generated Research script is missing $Marker."
                }
            }

            Set-Clipboard -Value $BacktestText
            $ClipboardVerification = Get-Clipboard -Raw

            if (
                $ClipboardVerification.TrimEnd() -ne
                $BacktestText.TrimEnd()
            ) {
                throw "QuantConnect backtest clipboard verification failed."
            }

            $Notepad = Get-Command notepad.exe `
                -ErrorAction SilentlyContinue

            if ($null -ne $Notepad) {
                Start-Process `
                    -FilePath $Notepad.Source `
                    -ArgumentList @(
                        "`"$ResearchScript`""
                    )
            }
            else {
                Invoke-Item -LiteralPath $ResearchScript
            }

            $RunDates = @($CurrentBatch.run_dates)

            Write-Host ""
            Write-Host "--- QuantConnect daily backtest/Research package ready ---"
            Write-Host "batch id:" $CurrentBatch.batch_id
            Write-Host "run date:" ($RunDates -join ", ")
            Write-Host "ingestion symbols:" $Manifest.symbol_count
            Write-Host "acquisition profile:" $AcquisitionProfile.profile_version
            Write-Host "underlying resolution:" $AcquisitionProfile.underlying_resolution
            Write-Host "option-chain resolution:" $AcquisitionProfile.option_chain_resolution
            Write-Host "option snapshot not before:" $AcquisitionProfile.option_chain_capture_not_before
            Write-Host "exact quote window:" $AcquisitionProfile.exact_quote_window
            Write-Host "expected runtime target minutes:" $AcquisitionProfile.expected_runtime_target_minutes
            Write-Host "hard runtime ceiling minutes:" $AcquisitionProfile.hard_runtime_ceiling_minutes
            Write-Host "backtest clipboard script:" $BacktestScript
            Write-Host "backtest readable source:" $ExpandedBacktestScript
            Write-Host "backtest clipboard bytes:" $Manifest.backtest_bytes
            Write-Host "QuantConnect limit:" $Manifest.backtest_cloud_editor_limit_bytes
            Write-Host "backtest size headroom:" $Manifest.backtest_cloud_editor_headroom_bytes
            Write-Host "research script:" $ResearchScript
            Write-Host "generation manifest:" $GenerationManifest

            $ExactQuoteMode = if (
                $CurrentBatch.PSObject.Properties.Name -contains
                "option_quote_export_mode"
            ) {
                [string]$CurrentBatch.option_quote_export_mode
            }
            else {
                "legacy_unpinned"
            }

            $ExactQuoteTemplateSha = if (
                $CurrentBatch.PSObject.Properties.Name -contains
                "exact_quote_template_sha256"
            ) {
                [string]$CurrentBatch.exact_quote_template_sha256
            }
            else {
                "not_available"
            }

            Write-Host (
                "exact option quote mode: " +
                $ExactQuoteMode
            )
            Write-Host (
                "exact quote template SHA256: " +
                $ExactQuoteTemplateSha
            )
            Write-Host "backtest clipboard verification: passed"
            Write-Host "research script opened locally: yes"
            Write-Host ""
            Write-Host "1. Paste the clipboard into the QuantConnect backtest project."
            Write-Host "2. Run the backtest and confirm SIGNALFORGE_DAILY_BACKTEST_EXPORT is ready."
            Write-Host "3. Copy the opened Research script into QuantConnect Research and run it."
            Write-Host "4. Copy the complete text-box output, then run:"
            Write-Host ".\tools\run_signalforge_daily_refresh.ps1 finish"
        }
        elseif ($null -ne $CurrentBatch) {
            throw (
                "The current EOD batch is not a backtest/Research package. " +
                "state=" + [string]$CurrentBatch.state
            )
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

    $ClosurePath = Join-Path `
        $WorkflowRoot `
        "latest_closure.json"

    if (Test-Path -LiteralPath $ClosurePath) {
        $Closure = Get-Content `
            -LiteralPath $ClosurePath `
            -Raw |
            ConvertFrom-Json

        $DailyCore = $Closure.daily_core

        if ($Closure.is_ready -eq $true) {
            if ($null -eq $DailyCore) {
                throw (
                    "Ready daily-refresh closure is missing the " +
                    "daily-core result."
                )
            }

            if ($DailyCore.is_ready -ne $true) {
                throw (
                    "Ready daily-refresh closure contains a non-ready " +
                    "daily-core result."
                )
            }

            if (
                [string]$DailyCore.decision_date -ne
                [string]$Closure.market_target_date
            ) {
                throw (
                    "Daily-core decision date does not match the latest " +
                    "promoted EOD date."
                )
            }

            $ExpectedRunPrefix = (
                ([string]$Closure.market_target_date) -replace "-", ""
            ) + "_"

            if (
                -not (
                    [string]$DailyCore.run_id
                ).StartsWith($ExpectedRunPrefix)
            ) {
                throw (
                    "Daily-core run ID does not match the refreshed " +
                    "decision date."
                )
            }

            Write-Host ""
            Write-Host "--- Daily-core refresh closure ---"
            Write-Host "decision date:" $DailyCore.decision_date
            Write-Host "run id:" $DailyCore.run_id
            Write-Host "decision state:" $DailyCore.daily_decision_state
            Write-Host "execution context state:" `
                $DailyCore.execution_context.decision_state
            Write-Host "closure:" $DailyCore.closure
        }
    }

    if (-not $AllowFredRevisions) {
        Write-Host (
            "If status reports FRED revision approval required, rerun " +
            "finish with -AllowFredRevisions after review."
        )
    }
}

Write-Host ""
Write-Host "SignalForge daily refresh action completed."
