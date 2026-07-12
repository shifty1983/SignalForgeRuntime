param(
    [Parameter(Position = 0)]
    [ValidateSet("prepare", "promote", "run", "status")]
    [string]$Action = "run",

    [switch]$FromClipboard
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

$env:PYTHONPATH = "src"

$RefreshRoot = "artifacts\daily_eod_refresh"
$InboxDir = Join-Path $RefreshRoot "inbox"
$LogDir = Join-Path $RefreshRoot "logs"
$LatestExport = Join-Path $InboxDir "latest_chunk_export.txt"

New-Item -ItemType Directory -Force -Path $InboxDir | Out-Null
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"

$LogPath = Join-Path `
    $LogDir `
    ("daily_eod_refresh_{0}_{1}.log" -f $Action, $Timestamp)

$StdoutPath = Join-Path `
    $LogDir `
    ("daily_eod_refresh_{0}_{1}.stdout.log" -f $Action, $Timestamp)

$StderrPath = Join-Path `
    $LogDir `
    ("daily_eod_refresh_{0}_{1}.stderr.log" -f $Action, $Timestamp)

if ($FromClipboard) {
    $ClipboardText = Get-Clipboard -Raw

    if ([string]::IsNullOrWhiteSpace($ClipboardText)) {
        throw "The clipboard is empty."
    }

    if (-not $ClipboardText.Contains("SF_CHUNK_JSONL_BEGIN")) {
        throw "The clipboard does not contain SF_CHUNK_JSONL_BEGIN."
    }

    if (-not $ClipboardText.Contains("SF_CHUNK_JSONL_END")) {
        throw "The clipboard does not contain SF_CHUNK_JSONL_END."
    }

    Set-Content `
        -Path $LatestExport `
        -Value $ClipboardText `
        -Encoding UTF8

    Write-Host ""
    Write-Host "Saved clipboard export:"
    Write-Host ([System.IO.Path]::GetFullPath($LatestExport))
}

$PythonPath = (Get-Command python -ErrorAction Stop).Source

Write-Host ""
Write-Host "--- daily EOD refresh ---"
Write-Host "action:" $Action
Write-Host "python:" $PythonPath
Write-Host "log:" ([System.IO.Path]::GetFullPath($LogPath))

$Process = Start-Process `
    -FilePath $PythonPath `
    -ArgumentList @(
        "-m",
        "signalforge.data.daily_eod_refresh_auto_cli",
        $Action
    ) `
    -WorkingDirectory $RepoRoot `
    -RedirectStandardOutput $StdoutPath `
    -RedirectStandardError $StderrPath `
    -Wait `
    -PassThru `
    -NoNewWindow

$OutputLines = @()

if (Test-Path $StdoutPath) {
    $OutputLines += Get-Content $StdoutPath
}

if (Test-Path $StderrPath) {
    $ErrorLines = @(Get-Content $StderrPath)

    if ($ErrorLines.Count -gt 0) {
        $OutputLines += ""
        $OutputLines += "--- Python stderr ---"
        $OutputLines += $ErrorLines
    }
}

$OutputLines |
    Set-Content `
        -Path $LogPath `
        -Encoding UTF8

$OutputLines |
    ForEach-Object {
        Write-Host $_
    }

$RefreshExitCode = $Process.ExitCode

Write-Host ""
Write-Host "exit_code:" $RefreshExitCode

if ($RefreshExitCode -ne 0) {
    $AbsoluteLogPath = [System.IO.Path]::GetFullPath($LogPath)

    throw (
        "Daily EOD refresh action failed: {0}. Diagnostic log: {1}" `
        -f $Action, $AbsoluteLogPath
    )
}

Write-Host ""
Write-Host "Daily EOD refresh action completed."
