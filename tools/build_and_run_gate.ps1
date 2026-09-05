param(
    [Parameter(Mandatory = $true)]
    [string]$PackageFile
)

$ErrorActionPreference = "Stop"

# Normalize path
$PackagePath = (Resolve-Path $PackageFile).Path

# Read entire consolidated package block
$Content = Get-Content $PackagePath -Raw

# Parse block sections
$Files = @{}
$CurrentName = $null
$CurrentContent = New-Object System.Text.StringBuilder

foreach ($line in $Content.Split("`n")) {
    if ($line -match "^<<<FILE:(.+)>>>" ) {
        # Save previous file if any
        if ($CurrentName) {
            $Files[$CurrentName] = $CurrentContent.ToString()
            $CurrentContent.Clear() | Out-Null
        }
        $CurrentName = $Matches[1].Trim()
        continue
    }
    if ($line -match "^<<<END>>>") {
        if ($CurrentName) {
            $Files[$CurrentName] = $CurrentContent.ToString()
        }
        break
    }
    if ($CurrentName) {
        $CurrentContent.AppendLine($line) | Out-Null
    }
}

if ($Files.Count -eq 0) {
    throw "No files found in package block."
}

# Determine gate folder name from package file
$GateName = [System.IO.Path]::GetFileNameWithoutExtension($PackagePath)
$GateDir = Join-Path (Split-Path $PackagePath -Parent) $GateName

# Create gate folder
if (Test-Path $GateDir) {
    Remove-Item $GateDir -Recurse -Force
}
New-Item -ItemType Directory -Path $GateDir | Out-Null

# Write each file
foreach ($name in $Files.Keys) {
    $OutPath = Join-Path $GateDir $name
    $Files[$name] | Out-File -FilePath $OutPath -Encoding UTF8
    Write-Host "Created file: $OutPath"
}

# ZIP the gate folder
$ZipPath = "$GateDir.zip"
if (Test-Path $ZipPath) {
    Remove-Item $ZipPath -Force
}
Compress-Archive -Path $GateDir -DestinationPath $ZipPath -Force
Write-Host "Packaged gate ZIP: $ZipPath"

# Scratch directory for execution
$RunDir = "C:\sf_gate"
Remove-Item $RunDir -Recurse -Force -ErrorAction SilentlyContinue
Expand-Archive -LiteralPath $ZipPath -DestinationPath $RunDir -Force

# Find runner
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
