param(
    [Parameter(Mandatory = $true)]
    [string]$Zip
)

$ErrorActionPreference = "Stop"

# Normalize ZIP path
$ZipPath = (Resolve-Path $Zip).Path

# Scratch directory for running gates
$RunDir = "C:\sf_gate"

# Reset scratch directory
Remove-Item $RunDir -Recurse -Force -ErrorAction SilentlyContinue
Expand-Archive -LiteralPath $ZipPath -DestinationPath $RunDir -Force

# Find runner (first .ps1 file)
$Runner = Get-ChildItem $RunDir -Filter *.ps1 | Select-Object -First 1

if (-not $Runner) {
    throw "No runner (.ps1) found in extracted gate."
}

Write-Host "Running gate:"
Write-Host "  $Runner"

# Execute runner
& $Runner -RepositoryRoot "C:\Users\02011715\Documents\SignalForgeRuntime"

Write-Host ""
Write-Host "Gate execution complete."
Write-Host "Terminal output:"
Write-Host "  artifacts/current_run/terminal_output/compact_result.txt"
Write-Host "  artifacts/current_run/terminal_output/errors.txt"
Write-Host "  artifacts/current_run/terminal_output/run_console.txt"
