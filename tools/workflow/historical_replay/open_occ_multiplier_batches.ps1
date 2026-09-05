param(
    [Parameter(Mandatory = $true)]
    [string]$BatchManifest,
    [Parameter(Mandatory = $true)]
    [string]$ImportDirectory,
    [switch]$OpenBrowser
)

$manifestPath = (Resolve-Path -LiteralPath $BatchManifest).Path
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ([int]$manifest.unique_symbol_count -ne 123) {
    throw "Expected 123 symbols in frozen batch manifest."
}
if ([int]$manifest.batch_count -lt 8 -or [int]$manifest.batch_count -gt 15) {
    throw "Batch count must remain between 8 and 15."
}

New-Item -ItemType Directory -Force -Path $ImportDirectory | Out-Null
Write-Host "Manual OCC CSV directory: $((Resolve-Path -LiteralPath $ImportDirectory).Path)"
Write-Host "Do not edit exported CSV files. This helper does not scrape or submit forms."

foreach ($batch in ($manifest.batches | Sort-Object batch_number)) {
    Write-Host ""
    Write-Host ("[{0}] symbols={1} series={2}" -f $batch.batch_id, ($batch.symbols -join ', '), $batch.required_series_count)
    Write-Host ("Keyword query: {0}" -f $batch.keyword_query)
    Write-Host ("Browser URL: {0}" -f $batch.browser_ready_url)
    Write-Host ("Filters: category=Contract Adjustment + Options; posted date <= {0}; effective date <= {1}" -f $batch.required_filters.posted_date_end, $batch.required_filters.effective_date_end)
    Write-Host ("Save CSV as: {0}" -f (Join-Path $ImportDirectory $batch.expected_csv_filename))
    if ($OpenBrowser) {
        Start-Process -FilePath $batch.browser_ready_url
    }
}

Write-Host ""
Write-Host "After all CSV exports are saved, prepare the per-series authority JSONL and run the strict importer."
