[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('Run', 'Resume', 'Status', 'CleanupReport', 'RunBatch', 'ResumeBatch', 'BatchStatus', 'BatchCleanupReport', 'PrepareFullCampaign')]
    [string]$Command,
    [string]$Date,
    [string]$StartDate,
    [string]$EndDate,
    [string]$CampaignManifest,
    [string]$AcceptedPrefixReference,
    [string[]]$IsolatedRun,
    [Parameter(Mandatory = $true)]
    [string]$OutputRoot,
    [ValidateSet(7, 13)]
    [int]$StopAfterStage = 13
)

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$python = Join-Path $repoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Repository .venv interpreter not found.'
}
$module = 'tools.workflow.historical_replay.signalforge_single_operator_history_v100'
$batchModule = 'tools.workflow.historical_replay.signalforge_single_operator_historical_batch_v100'
$root = $OutputRoot
if (-not [System.IO.Path]::IsPathRooted($root)) {
    $root = Join-Path $repoRoot $root
}
$args = @('-B', '-m', $module)
switch ($Command) {
    'PrepareFullCampaign' {
        if (-not $AcceptedPrefixReference -or -not $IsolatedRun -or $IsolatedRun.Count -ne 7) {
            throw 'PrepareFullCampaign requires -AcceptedPrefixReference and seven -IsolatedRun DATE=PATH arguments.'
        }
        $prefixPath = $AcceptedPrefixReference
        if (-not [System.IO.Path]::IsPathRooted($prefixPath)) { $prefixPath = Join-Path $repoRoot $prefixPath }
        $args = @('-B', '-m', $batchModule, 'prepare-full-campaign', '--output-path', $root, '--accepted-prefix-reference', $prefixPath)
        foreach ($item in $IsolatedRun) {
            $parts = $item.Split('=', 2)
            if ($parts.Count -ne 2) { throw 'Each -IsolatedRun must use DATE=PATH.' }
            $runPath = $parts[1]
            if (-not [System.IO.Path]::IsPathRooted($runPath)) { $runPath = Join-Path $repoRoot $runPath }
            $args += @('--isolated-run', ($parts[0] + '=' + $runPath))
        }
    }
    'RunBatch' {
        if ($CampaignManifest) {
            $plan = $CampaignManifest
            if (-not [System.IO.Path]::IsPathRooted($plan)) { $plan = Join-Path $repoRoot $plan }
            $args = @('-B', '-m', $batchModule, 'run-batch', '--campaign-manifest', $plan, '--output-root', $root)
        } else {
            if (-not $StartDate -or -not $EndDate) { throw 'RunBatch requires -CampaignManifest or -StartDate and -EndDate (inclusive, YYYY-MM-DD).' }
            $args = @('-B', '-m', $batchModule, 'run-batch', '--start-date', $StartDate, '--end-date', $EndDate, '--output-root', $root)
        }
    }
    'ResumeBatch' { $args = @('-B', '-m', $batchModule, 'resume-batch', '--output-root', $root) }
    'BatchStatus' { $args = @('-B', '-m', $batchModule, 'batch-status', '--output-root', $root) }
    'BatchCleanupReport' { $args = @('-B', '-m', $batchModule, 'batch-cleanup-report', '--output-root', $root) }
    'Run' {
        if (-not $Date) { throw 'Run requires -Date YYYY-MM-DD.' }
        $args += @('run', '--date', $Date, '--output-root', $root, '--stop-after-stage', [string]$StopAfterStage)
    }
    'Resume' {
        if (-not $Date) { throw 'Resume requires -Date YYYY-MM-DD and -OutputRoot.' }
        $statusText = & $python -B -m $module status --output-root $root | Out-String
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        $status = $statusText | ConvertFrom-Json
        if ($status.decision_date -ne $Date) { throw 'Resume date does not match the recorded run date.' }
        $args += @('resume', '--output-root', $root)
    }
    'Status' { $args += @('status', '--output-root', $root) }
    'CleanupReport' { $args += @('cleanup-report', '--output-root', $root) }
}
Push-Location $repoRoot
try {
    & $python @args
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally { Pop-Location }
