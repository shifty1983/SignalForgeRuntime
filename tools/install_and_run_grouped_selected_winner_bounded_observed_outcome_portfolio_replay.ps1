[CmdletBinding()]
param(
    [string]$RepoRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [ValidateRange(1,64)][int]$Threads = 4,
    [string]$MemoryLimit = "8GB"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Assert-File {
    param([string]$Path,[string]$Label)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Missing ${Label}: $Path"
    }
}

function Write-JsonFile {
    param([string]$Path,[object]$Value)
    $Parent = Split-Path -Parent $Path
    if ($Parent) {
        New-Item -ItemType Directory -Path $Parent -Force | Out-Null
    }
    $Value | ConvertTo-Json -Depth 100 |
        Set-Content -LiteralPath $Path -Encoding UTF8
}

function Read-JsonFile {
    param([string]$Path)
    Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json
}

function Invoke-PythonLogged {
    param(
        [string]$PythonPath,
        [string[]]$PythonArgs,
        [string]$StdoutPath,
        [string]$StderrPath
    )
    $Old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $PythonPath @PythonArgs 1> $StdoutPath 2> $StderrPath
        return [int]$LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $Old
    }
}

$RepoRoot = (Resolve-Path -LiteralPath $RepoRoot).Path
$PackageRoot = $PSScriptRoot
$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
Assert-File $Python "repository Python"

$ShadowSource = Join-Path $RepoRoot "src\signalforge\backtesting\grouped_selected_held_contract_backfill_shadow_merge.py"
Assert-File $ShadowSource "passing shadow-merge source"
$ShadowSourceHash = (
    Get-FileHash -LiteralPath $ShadowSource -Algorithm SHA256
).Hash.ToLowerInvariant()
$ExpectedShadowSourceHash = "2611dd67d1ff547a15354b8c2c187cee369ef354b9847fd01c915902571ad196"
if ($ShadowSourceHash -ne $ExpectedShadowSourceHash) {
    throw "Shadow-merge source hash mismatch.`nExpected: $ExpectedShadowSourceHash`nActual:   $ShadowSourceHash"
}

$Timestamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$RunRoot = Join-Path $RepoRoot "artifacts\gswboopr\$Timestamp"
$OutputDir = Join-Path $RunRoot "o"
$BundleDir = Join-Path $RunRoot "bundle"
$BackupRoot = Join-Path $RepoRoot "artifacts\source_backups\gswboopr_$Timestamp"
New-Item -ItemType Directory -Force `
    -Path $OutputDir,$BundleDir,$BackupRoot |
    Out-Null

$InstallItems = @(
    @{
        Source = Join-Path $PackageRoot "src\signalforge\backtesting\grouped_selected_winner_bounded_observed_outcome_portfolio_replay.py"
        Target = Join-Path $RepoRoot "src\signalforge\backtesting\grouped_selected_winner_bounded_observed_outcome_portfolio_replay.py"
    },
    @{
        Source = Join-Path $PackageRoot "src\signalforge\backtesting\grouped_selected_winner_bounded_observed_outcome_portfolio_replay_cli.py"
        Target = Join-Path $RepoRoot "src\signalforge\backtesting\grouped_selected_winner_bounded_observed_outcome_portfolio_replay_cli.py"
    },
    @{
        Source = Join-Path $PackageRoot "tests\test_grouped_selected_winner_bounded_observed_outcome_portfolio_replay.py"
        Target = Join-Path $RepoRoot "tests\test_grouped_selected_winner_bounded_observed_outcome_portfolio_replay.py"
    },
    @{
        Source = Join-Path $PackageRoot "install_and_run_grouped_selected_winner_bounded_observed_outcome_portfolio_replay.ps1"
        Target = Join-Path $RepoRoot "tools\install_and_run_grouped_selected_winner_bounded_observed_outcome_portfolio_replay.ps1"
    }
)

$InstallRecords = @()
foreach ($Item in $InstallItems) {
    Assert-File $Item.Source "package source"
    New-Item -ItemType Directory -Force `
        -Path (Split-Path -Parent $Item.Target) |
        Out-Null

    $BackupPath = $null
    $PreviousHash = $null
    if (Test-Path -LiteralPath $Item.Target -PathType Leaf) {
        $SafeName = (
            $Item.Target.Substring($RepoRoot.Length).TrimStart("\") `
                -replace "[:\\/]","_"
        )
        $BackupPath = Join-Path $BackupRoot $SafeName
        Copy-Item -LiteralPath $Item.Target `
            -Destination $BackupPath -Force
        $PreviousHash = (
            Get-FileHash -LiteralPath $Item.Target -Algorithm SHA256
        ).Hash.ToLowerInvariant()
    }

    Copy-Item -LiteralPath $Item.Source `
        -Destination $Item.Target -Force
    $InstalledHash = (
        Get-FileHash -LiteralPath $Item.Target -Algorithm SHA256
    ).Hash.ToLowerInvariant()
    $PackageHash = (
        Get-FileHash -LiteralPath $Item.Source -Algorithm SHA256
    ).Hash.ToLowerInvariant()
    if ($InstalledHash -ne $PackageHash) {
        throw "Installed hash mismatch: $($Item.Target)"
    }

    $InstallRecords += [pscustomobject]@{
        source = $Item.Source
        target = $Item.Target
        backup_path = $BackupPath
        previous_sha256 = $PreviousHash
        installed_sha256 = $InstalledHash
    }
}

$InstallManifest = Join-Path $RunRoot "source_install_manifest.json"
Write-JsonFile $InstallManifest ([ordered]@{
    artifact_type = "signalforge_grouped_selected_winner_bounded_observed_outcome_portfolio_replay_source_install_manifest"
    installed_utc = $Timestamp
    repo_root = $RepoRoot
    backup_root = $BackupRoot
    files = $InstallRecords
    canonical_mutation_policy = "none"
    commit_performed = $false
})

$TestOut = Join-Path $RunRoot "focused_tests_stdout.log"
$TestErr = Join-Path $RunRoot "focused_tests_stderr.log"
Push-Location $RepoRoot
try {
    $TestExit = Invoke-PythonLogged $Python @(
        "-m","pytest","-q","-p","no:cacheprovider",
        "tests\test_grouped_selected_winner_bounded_observed_outcome_portfolio_replay.py"
    ) $TestOut $TestErr
}
finally {
    Pop-Location
}
if ($TestExit -ne 0) {
    Get-Content -LiteralPath $TestOut -Raw
    Get-Content -LiteralPath $TestErr -Raw
    throw "Focused tests failed: $TestExit"
}

$RunOut = Join-Path $RunRoot "observed_portfolio_replay_stdout.log"
$RunErr = Join-Path $RunRoot "observed_portfolio_replay_stderr.log"

"`n--- bounded observed-outcome portfolio replay ---"
Push-Location $RepoRoot
try {
    $ReplayExit = Invoke-PythonLogged $Python @(
        "-m","signalforge.backtesting.grouped_selected_winner_bounded_observed_outcome_portfolio_replay_cli",
        "--repo-root",$RepoRoot,
        "--output-dir",$OutputDir,
        "--threads",$Threads.ToString(),
        "--memory-limit",$MemoryLimit
    ) $RunOut $RunErr
}
finally {
    Pop-Location
}

if (Test-Path -LiteralPath $RunOut -PathType Leaf) {
    Get-Content -LiteralPath $RunOut -Raw
}
if ($ReplayExit -ne 0 -and (Test-Path -LiteralPath $RunErr -PathType Leaf)) {
    "`n--- observed portfolio replay stderr ---"
    Get-Content -LiteralPath $RunErr -Raw
}

$SummaryPath = Join-Path $OutputDir "signalforge_grouped_selected_winner_bounded_observed_outcome_portfolio_replay_summary.json"
$Summary = $null
if (Test-Path -LiteralPath $SummaryPath -PathType Leaf) {
    $Summary = Read-JsonFile $SummaryPath
}

$Checks = [ordered]@{
    focused_tests_passed = ($TestExit -eq 0)
    replay_exit_code_zero = ($ReplayExit -eq 0)
    summary_created = ($null -ne $Summary)
    summary_ready = (
        $null -ne $Summary -and [bool]$Summary.is_ready
    )
    blockers_zero = (
        $null -ne $Summary -and [int]$Summary.blocker_count -eq 0
    )
    portfolio_replay_performed = (
        $null -ne $Summary -and
        [bool]$Summary.portfolio_replay_performed
    )
    selected_winners_exact = (
        $null -ne $Summary -and
        [int]$Summary.coverage.selected_winner_count -eq 7150
    )
    complete_observed_exact = (
        $null -ne $Summary -and
        [int]$Summary.coverage.complete_observed_winner_count -eq 6425
    )
    noncomplete_skips_exact = (
        $null -ne $Summary -and
        [int]$Summary.coverage.noncomplete_explicit_skip_count -eq 725
    )
    full_stream_claim_not_authorized = (
        $null -ne $Summary -and
        -not [bool]$Summary.assessment.complete_decision_stream_portfolio_claim_authorized
    )
    training_not_authorized = (
        $null -ne $Summary -and
        -not [bool]$Summary.training_authorized
    )
    canonical_mutation_none = (
        $null -ne $Summary -and
        [string]$Summary.canonical_mutation_policy -eq "none"
    )
    promotion_none = (
        $null -ne $Summary -and
        -not [bool]$Summary.promotion_performed
    )
    commit_none = (
        $null -ne $Summary -and
        -not [bool]$Summary.commit_performed
    )
}

$Blockers = @(
    $Checks.GetEnumerator() |
        Where-Object { -not $_.Value } |
        ForEach-Object { $_.Key }
)

$ValidationPath = Join-Path $RunRoot "validation.json"
Write-JsonFile $ValidationPath ([ordered]@{
    artifact_type = "signalforge_grouped_selected_winner_bounded_observed_outcome_portfolio_replay_validation"
    is_ready = ($Blockers.Count -eq 0)
    blocker_count = $Blockers.Count
    blockers = $Blockers
    checks = $Checks
    observed_outcome_portfolio_replay_complete = (
        $null -ne $Summary -and
        [bool]$Summary.assessment.observed_outcome_portfolio_replay_complete
    )
    complete_decision_stream_portfolio_claim_authorized = $false
    probability_scaled_position_sizing_authorized = $false
    expectancy_training_authorized = $false
    canonical_mutation_policy = "none"
    promotion_performed = $false
    commit_performed = $false
})

Get-ChildItem -LiteralPath $OutputDir -Recurse -File `
    -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Extension -in @(".json",".csv") -and
        $_.Name -notlike "*.jsonl"
    } |
    ForEach-Object {
        $Relative = $_.FullName.Substring($OutputDir.Length).TrimStart("\")
        $SafeName = $Relative -replace "[:\\/]","__"
        Copy-Item -LiteralPath $_.FullName `
            -Destination (Join-Path $BundleDir $SafeName) -Force
    }

foreach ($File in @(
    $ValidationPath,
    $InstallManifest,
    $TestOut,
    $TestErr,
    $RunOut,
    $RunErr
)) {
    if (Test-Path -LiteralPath $File -PathType Leaf) {
        Copy-Item -LiteralPath $File `
            -Destination (
                Join-Path $BundleDir (Split-Path -Leaf $File)
            ) -Force
    }
}

@"
# SignalForge bounded observed-outcome portfolio replay

This result uses the existing core-backed selected-trade-sequence and
position-sizing path plus the existing equity reconstruction and metrics
reporting path.

The replay is restricted to the 6,425 selected winners with complete observed
outcomes. The 725 noncomplete selected decisions remain explicit skips.

It does not authorize a complete decision-stream claim, lower-rank backfill,
capital reallocation after missing outcomes, probability-scaled sizing,
expectancy training, canonical mutation, promotion or commit.
"@ | Set-Content -LiteralPath (
    Join-Path $BundleDir "README.md"
) -Encoding UTF8

$ZipHelper = Join-Path $PackageRoot "tools\create_result_zip.py"
Assert-File $ZipHelper "result ZIP helper"

$ResultZip = Join-Path $RepoRoot "artifacts\signalforge_grouped_selected_winner_bounded_observed_outcome_portfolio_replay_results_$Timestamp.zip"
$ZipOut = Join-Path $RunRoot "result_zip_stdout.log"
$ZipErr = Join-Path $RunRoot "result_zip_stderr.log"
$ZipExit = Invoke-PythonLogged $Python @(
    $ZipHelper,
    "--source-dir",$BundleDir,
    "--destination-zip",$ResultZip,
    "--attempts","20",
    "--delay-seconds","0.5"
) $ZipOut $ZipErr

if ($ZipExit -ne 0 -or -not (Test-Path -LiteralPath $ResultZip -PathType Leaf)) {
    if (Test-Path -LiteralPath $ZipOut) {
        Get-Content -LiteralPath $ZipOut -Raw
    }
    if (Test-Path -LiteralPath $ZipErr) {
        Get-Content -LiteralPath $ZipErr -Raw
    }
    throw "Result ZIP creation failed: exit=$ZipExit path=$ResultZip"
}

$ResultHash = (
    Get-FileHash -LiteralPath $ResultZip -Algorithm SHA256
).Hash.ToLowerInvariant()

"`n--- result bundle ---"
"Result ZIP:     $ResultZip"
"Result SHA-256: $ResultHash"
"Selection:      7,150 rank-one winners preserved; 6,425 filtered before sequence"
"Observed:       6,425 complete outcomes replayed"
"Noncomplete:    725 retained as explicit skips"
'Sizing:         fixed core-default 100k / 1% / $1,000 cap'
"Portfolio:      bounded observed-outcome replay completed"
"Full stream:    claim not authorized"
"Expectancy:     not trained"
"Canonical:      no mutation"
"Promotion:      none"
"Commit:         none"

if ($Blockers.Count -gt 0) {
    throw "Validation failed: $($Blockers -join ', ')"
}
