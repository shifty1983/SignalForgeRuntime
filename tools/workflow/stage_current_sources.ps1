$ErrorActionPreference = "Stop"

$Repo = "C:\Users\02011715\Documents\SignalForgeRuntime"
$CurrentRun = Join-Path $Repo "artifacts\current_run"
$ManifestPath = Join-Path $CurrentRun "workflow_manifest.json"

$Sources = @(
    @{
        Name = "fred"
        Canonical = Join-Path $Repo "data\canonical\signalforge_pipeline\00_qc_source_root\source_support\fred_regime\fred_regime_pipeline\signalforge_fred_regime_pipeline.json"
        DestinationDir = Join-Path $CurrentRun "00_sources\fred"
    },
    @{
        Name = "market_price"
        Canonical = Join-Path $Repo "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\market_price\signalforge_qc_replay_market_price_behavior_input.json"
        DestinationDir = Join-Path $CurrentRun "00_sources\market_price"
    },
    @{
        Name = "options"
        Canonical = Join-Path $Repo "data\canonical\signalforge_pipeline\00_qc_source_root\source_raw\options_data\signalforge_option_contract_execution_features_v21.jsonl"
        DestinationDir = Join-Path $CurrentRun "00_sources\options"
    }
)

Write-Host "`n--- stage canonical sources into current_run ---"
Write-Host "repo:        $Repo"
Write-Host "current run: $CurrentRun"
Write-Host ""
Write-Host "Canonical files will NOT be moved or deleted."
Write-Host "Current-run source snapshots will be copied into 00_sources."
Write-Host ""

if (-not (Test-Path $CurrentRun)) {
    throw "Current-run scaffold is missing: $CurrentRun"
}

$Results = @{}

foreach ($Source in $Sources) {
    $Name = $Source.Name
    $Canonical = $Source.Canonical
    $DestinationDir = $Source.DestinationDir

    New-Item -ItemType Directory -Path $DestinationDir -Force | Out-Null

    if (-not (Test-Path $Canonical)) {
        Write-Warning "$Name canonical source missing: $Canonical"
        $Results[$Name] = @{
            state = "canonical_source_missing"
            canonical_path = $Canonical
        }
        continue
    }

    $FileName = Split-Path $Canonical -Leaf
    $Destination = Join-Path $DestinationDir $FileName

    $SourceHash = (Get-FileHash -Algorithm SHA256 -Path $Canonical).Hash.ToLowerInvariant()
    $SourceSize = (Get-Item $Canonical).Length

    if (Test-Path $Destination) {
        $DestHash = (Get-FileHash -Algorithm SHA256 -Path $Destination).Hash.ToLowerInvariant()

        if ($DestHash -eq $SourceHash) {
            Write-Host "[$Name] already staged and hash-identical."
        }
        else {
            Write-Host "[$Name] replacing stale current-run snapshot."
            Remove-Item -Path $Destination -Force
            Copy-Item -Path $Canonical -Destination $Destination
        }
    }
    else {
        Write-Host "[$Name] staging canonical snapshot..."
        Copy-Item -Path $Canonical -Destination $Destination
    }

    $FinalHash = (Get-FileHash -Algorithm SHA256 -Path $Destination).Hash.ToLowerInvariant()
    $FinalSize = (Get-Item $Destination).Length

    if ($FinalHash -ne $SourceHash) {
        throw "[$Name] post-copy SHA256 mismatch."
    }

    $Results[$Name] = @{
        state = "staged"
        canonical_path = $Canonical
        current_run_path = $Destination
        sha256 = $FinalHash
        bytes = $FinalSize
    }

    Write-Host "[$Name] staged"
    Write-Host "  canonical: $Canonical"
    Write-Host "  current:   $Destination"
    Write-Host "  sha256:    $FinalHash"
    Write-Host "  bytes:     $FinalSize"
    Write-Host ""
}

# Update current-run manifest without destroying existing fields.
$Manifest = @{}
if (Test-Path $ManifestPath) {
    $Manifest = Get-Content $ManifestPath -Raw | ConvertFrom-Json -AsHashtable
}

if (-not $Manifest.ContainsKey("artifact_type")) {
    $Manifest["artifact_type"] = "signalforge_current_run_manifest"
}
if (-not $Manifest.ContainsKey("retention_policy")) {
    $Manifest["retention_policy"] = "canonical_plus_current_run_only"
}
$Manifest["source_snapshots"] = $Results
$Manifest["source_snapshot_updated_at"] = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")

$Manifest | ConvertTo-Json -Depth 12 | Set-Content -Path $ManifestPath -Encoding UTF8

Write-Host "--- source staging complete ---"
Write-Host "manifest: $ManifestPath"
Write-Host ""
Write-Host "Canonical authorities remain untouched."
