param(
    [Parameter(Mandatory = $true)]
    [string]$Folder
)

# Normalize folder path
$FolderPath = (Resolve-Path $Folder).Path

# Output ZIP name
$ZipPath = "$FolderPath.zip"

# Remove existing ZIP if present
if (Test-Path $ZipPath) {
    Remove-Item $ZipPath -Force
}

# Create ZIP archive
Compress-Archive -Path $FolderPath -DestinationPath $ZipPath -Force

Write-Host "Packaged gate:"
Write-Host "  $ZipPath"
