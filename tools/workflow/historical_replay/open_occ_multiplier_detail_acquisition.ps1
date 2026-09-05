param(
    [Parameter(Mandatory = $true)]
    [string]$DetailManifest,
    [Parameter(Mandatory = $true)]
    [string]$ImportDirectory,
    [switch]$OpenBrowser
)

$manifestPath = (Resolve-Path -LiteralPath $DetailManifest).Path
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ([int]$manifest.required_contract_count -ne 1757) {
    throw "Expected 1,757 required contracts in the detail manifest."
}
if ([int]$manifest.candidate_standard_contract_count -ne 1652) {
    throw "Expected 1,652 candidate standard contracts in the detail manifest."
}
if ([int]$manifest.ambiguous_contract_count -ne 105) {
    throw "Expected 105 ambiguous contracts in the detail manifest."
}

New-Item -ItemType Directory -Force -Path $ImportDirectory | Out-Null
$resolvedImportDirectory = (Resolve-Path -LiteralPath $ImportDirectory).Path
Write-Host "Manual OCC detail directory: $resolvedImportDirectory"
Write-Host "This helper only prints URLs and optionally opens the normal default browser."
Write-Host "It does not scrape, submit forms, or bypass OCC access controls."
Write-Host "Save complete pages as HTML using the exact filenames below."

Write-Host ""
Write-Host "OCC standard product specifications:"
foreach ($spec in ($manifest.standard_specifications | Sort-Object authority_id)) {
    Write-Host ("[{0}] {1}" -f $spec.authority_id, $spec.url)
    Write-Host ("Save as: {0}" -f (Join-Path $resolvedImportDirectory $spec.expected_filename))
    if ($OpenBrowser) {
        Start-Process -FilePath $spec.url
        Start-Sleep -Milliseconds 500
    }
}

Write-Host ""
Write-Host "Relevant OCC memo details:"
foreach ($memo in ($manifest.memo_detail_files | Sort-Object {[int]$_.memo_number})) {
    Write-Host ("[Memo {0}] affected={1} title={2}" -f $memo.memo_number, $memo.affected_contract_count, $memo.title)
    Write-Host ("Posted <= {0}; effective <= {1}" -f $manifest.decision_date, $manifest.decision_date)
    Write-Host ("Browser URL: {0}" -f $memo.browser_url)
    Write-Host ("Save as: {0}" -f (Join-Path $resolvedImportDirectory $memo.expected_filename))
    if ($OpenBrowser) {
        Start-Process -FilePath $memo.browser_url
        Start-Sleep -Milliseconds 500
    }
}

Write-Host ""
Write-Host "Manual steps: open each printed URL, apply OCC Contract Adjustment/Options context and the July 10, 2026 posted/effective boundary, save the complete page, and verify the filename."
Write-Host "Future-posted or future-effective evidence will be rejected by the strict importer. Do not save current Alpaca metadata."
