param(
    [Parameter(Mandatory = $true)]
    [string]$FinalRequirement,
    [Parameter(Mandatory = $true)]
    [string]$EvidenceDirectory,
    [switch]$OpenBrowser
)

$manifestPath = (Resolve-Path -LiteralPath $FinalRequirement).Path
$manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
if ([int]$manifest.required_contract_count -ne 1757) {
    throw "Expected 1,757 required historical contracts."
}
if ([int]$manifest.final_normative_spec_page_count -ne 2 -or [int]$manifest.final_memo_detail_page_count -ne 13) {
    throw "Final requirement must contain exactly 2 normative pages and 13 memo pages."
}
if ([int]$manifest.final_total_manual_page_count -ne 15) {
    throw "Final requirement must contain exactly 15 manual pages."
}

New-Item -ItemType Directory -Force -Path $EvidenceDirectory | Out-Null
$resolvedEvidenceDirectory = (Resolve-Path -LiteralPath $EvidenceDirectory).Path
$pages = @()
foreach ($spec in ($manifest.normative_specification_pages | Sort-Object product_class)) {
    $pages += [pscustomobject]@{
        Kind = "NORMATIVE_SPECIFICATION"
        Key = [string]$spec.product_class
        Label = "OCC $($spec.product_class) options product specifications"
        Url = [string]$spec.url
        ExpectedFilename = [string]$spec.expected_filename
    }
}
foreach ($memo in ($manifest.memo_detail_pages | Sort-Object {[int]$_.memo_number})) {
    $pages += [pscustomobject]@{
        Kind = "MEMO_DETAIL"
        Key = [string]$memo.memo_number
        Label = "OCC memo $($memo.memo_number)"
        Url = [string]$memo.expected_normal_browser_memo_url
        ExpectedFilename = [string]$memo.expected_filename
    }
}
if ($pages.Count -ne 15) {
    throw "Deterministic page list did not contain 15 pages."
}

Write-Host "Final OCC manual evidence directory: $resolvedEvidenceDirectory"
Write-Host "Pages are printed in deterministic order: specifications, then memo number."
Write-Host "This helper does not scrape, automate forms, use headless mode, or bypass Cloudflare."
Write-Host "Save each page as complete HTML using the exact filename shown."
Write-Host ""

$receiptRows = @()
$index = 0
foreach ($page in $pages) {
    $index++
    $target = Join-Path $resolvedEvidenceDirectory $page.ExpectedFilename
    Write-Host ("[{0}/15] {1}" -f $index, $page.Label)
    Write-Host ("URL: {0}" -f $page.Url)
    Write-Host ("Expected filename: {0}" -f $page.ExpectedFilename)
    Write-Host ("Expected path: {0}" -f $target)
    if ($OpenBrowser) {
        try {
            Set-Clipboard -Value $page.ExpectedFilename
            Write-Host "Filename copied to clipboard."
        }
        catch {
            Write-Host "Clipboard unavailable; type the expected filename manually."
        }
        Start-Process -FilePath $page.Url
        $null = Read-Host "Save the complete page, close or leave the browser, then press Enter"
        if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
            throw "Expected saved file was not found: $target"
        }
        $hash = Get-FileHash -Algorithm SHA256 -LiteralPath $target
        $size = (Get-Item -LiteralPath $target).Length
        Write-Host ("Saved and hashed: {0} bytes, SHA-256 {1}" -f $size, $hash.Hash)
        $receiptRows += [pscustomobject]@{
            index = $index
            kind = $page.Kind
            key = $page.Key
            url = $page.Url
            expected_filename = $page.ExpectedFilename
            path = $target
            sha256 = $hash.Hash.ToLowerInvariant()
            byte_size = $size
        }
    }
    Write-Host ""
}

if ($OpenBrowser) {
    $receiptPath = Join-Path $resolvedEvidenceDirectory "occ_final_manual_evidence_receipt.json"
    $receipt = [ordered]@{
        artifact_type = "signalforge_occ_final_manual_evidence_receipt"
        schema_version = "1.0.445mftfidbambs7"
        requirement_manifest = $manifestPath
        requirement_manifest_sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $manifestPath).Hash.ToLowerInvariant()
        evidence_directory = $resolvedEvidenceDirectory
        page_count = $receiptRows.Count
        pages = $receiptRows
        no_scraping = $true
        no_headless = $true
        no_access_control_bypass = $true
    }
    $receipt | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $receiptPath -Encoding UTF8
    Write-Host "Receipt: $receiptPath"
}
else {
    Write-Host "Print-only mode complete. Re-run with -OpenBrowser for sequential save verification and SHA-256 receipt."
}
