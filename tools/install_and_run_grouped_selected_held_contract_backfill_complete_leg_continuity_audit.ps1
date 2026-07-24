[CmdletBinding()]
param(
    [string]$RepoRoot = "C:\Users\02011715\Documents\SignalForgeRuntime",
    [string]$DeliveryPath = "",
    [ValidateRange(1,16)]
    [int]$Threads = 4,
    [string]$MemoryLimit = "8GB"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($DeliveryPath)) {
    $ArtifactDirectory = Join-Path $RepoRoot `
      "artifacts\held_contract_quantconnect_refresh"

    if (Test-Path -LiteralPath $ArtifactDirectory -PathType Container) {
        $DeliveryPath = $ArtifactDirectory
    }
    else {
        $DownloadedDirectory = Get-ChildItem `
          -LiteralPath "$HOME\Downloads" `
          -Directory `
          -Filter "held_contract_quantconnect_refresh*" |
          Sort-Object LastWriteTime -Descending |
          Select-Object -First 1

        if ($null -ne $DownloadedDirectory) {
            $DeliveryPath = $DownloadedDirectory.FullName
        }
        else {
            $DownloadedZip = Get-ChildItem `
              -LiteralPath "$HOME\Downloads" `
              -File `
              -Filter "held_contract_quantconnect_refresh*.zip" |
              Sort-Object LastWriteTime -Descending |
              Select-Object -First 1

            if ($null -ne $DownloadedZip) {
                $DeliveryPath = $DownloadedZip.FullName
            }
        }
    }
}

if ([string]::IsNullOrWhiteSpace($DeliveryPath)) {
    throw "No QuantConnect delivery directory or ZIP was found."
}

if (-not (Test-Path -LiteralPath $DeliveryPath)) {
    throw "QuantConnect delivery source does not exist: $DeliveryPath"
}

$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$Bootstrap = Join-Path $PSScriptRoot `
  "tools\install_and_run_grouped_selected_held_contract_backfill_complete_leg_continuity_audit.py"

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw "Missing repository Python: $Python"
}

if (-not (Test-Path -LiteralPath $Bootstrap -PathType Leaf)) {
    throw "Missing Python bootstrap: $Bootstrap"
}

& $Python $Bootstrap `
  --repo-root $RepoRoot `
  --delivery-path $DeliveryPath `
  --threads $Threads `
  --memory-limit $MemoryLimit

if ($LASTEXITCODE -ne 0) {
    throw "Complete-leg continuity audit failed."
}
