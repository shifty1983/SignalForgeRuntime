& {
    Set-Location "C:\Users\02011715\Documents\SignalForgeRuntime"
    $ErrorActionPreference = "Stop"

    $Stamp = [DateTime]::UtcNow.ToString("yyyyMMddTHHmmssZ")
    $Root = (Get-Location).Path
    $BundleName = "signalforge_stage17_18_handoff_$Stamp"
    $BundleRoot = Join-Path $Root "artifacts\$BundleName"
    $ZipPath = Join-Path $Root "artifacts\$BundleName.zip"

    New-Item -ItemType Directory -Force -Path $BundleRoot | Out-Null

    function Copy-RepoFile {
        param(
            [Parameter(Mandatory = $true)]
            [string]$RelativePath
        )

        $Source = Join-Path $Root $RelativePath

        if (-not (Test-Path -LiteralPath $Source -PathType Leaf)) {
            return
        }

        $Destination = Join-Path $BundleRoot $RelativePath
        $DestinationDirectory = Split-Path -Parent $Destination

        New-Item `
            -ItemType Directory `
            -Force `
            -Path $DestinationDirectory |
            Out-Null

        Copy-Item `
            -LiteralPath $Source `
            -Destination $Destination `
            -Force
    }

    $SourceFiles = @(
        "src\signalforge\backtesting\historical_strategy_quote_outcome_rows_builder.py",
        "src\signalforge\backtesting\historical_strategy_quote_outcome_rows_cli.py",
        "src\signalforge\backtesting\walk_forward_expectancy_availability_safe_builder.py",
        "src\signalforge\backtesting\walk_forward_expectancy_availability_safe_cli.py",
        "src\signalforge\engines\execution\capacity_policy.py",
        "src\signalforge\engines\strategy_selection\leg_selection.py",
        "src\signalforge\engines\strategy_selection\leg_execution_rule_alignment.py",
        "src\signalforge\engines\strategy_selection\vertical_pair_search.py",
        "src\signalforge\engines\strategy_selection\repaired_historical_strategy_candidates_v13_v21.py",
        "src\signalforge\engines\strategy_selection\term_structure_candidate_augmentation.py",
        "tests\test_historical_strategy_quote_outcome_theoretical_bounds.py",
        "tests\test_leg_selection_execution_rule_alignment.py",
        "tests\test_repaired_historical_strategy_candidates_asset_behavior.py",
        "tests\test_term_structure_candidate_augmentation_asset_behavior.py"
    )

    foreach ($RelativePath in $SourceFiles) {
        Copy-RepoFile -RelativePath $RelativePath
    }

    $EvidenceFiles = @(
        "artifacts\stage11_asset_behavior_patch\20260717T012731Z\signalforge_stage11_asset_behavior_patch_validation.json",
        "artifacts\stage12_asset_behavior_patch\20260717T014800Z\signalforge_stage12_asset_behavior_patch_validation.json",
        "artifacts\hs13_20260717T015518Z\signalforge_stage13_asset_behavior_shadow_validation.json",
        "artifacts\hs14_20260717T020603Z\signalforge_stage14_asset_behavior_corrected_validation.json",
        "artifacts\hs14_20260717T020603Z\signalforge_stage14_asset_behavior_corrected_closure.json",
        "artifacts\hs15_20260717T021607Z\signalforge_stage15_asset_behavior_shadow_validation.json",
        "artifacts\hs16_20260717T022442Z\signalforge_stage16_asset_behavior_shadow_validation.json",
        "artifacts\hs16_20260717T022442Z\signalforge_stage16_asset_behavior_shadow_closure.json",
        "artifacts\hs16_20260717T022442Z\stage16_shadow\signalforge_historical_strategy_leg_selection_rows_summary.json",
        "artifacts\hb17_20260717T001257Z\17\signalforge_historical_strategy_quote_outcome_rows_summary.json",
        "artifacts\hb17_20260717T001257Z\18\signalforge_walk_forward_expectancy_summary.json"
    )

    foreach ($RelativePath in $EvidenceFiles) {
        Copy-RepoFile -RelativePath $RelativePath
    }

    $MetadataRoot = Join-Path $BundleRoot "_handoff"
    New-Item -ItemType Directory -Force -Path $MetadataRoot | Out-Null

    git status --short |
        Set-Content `
            -LiteralPath (Join-Path $MetadataRoot "git_status.txt") `
            -Encoding utf8

    git diff --stat |
        Set-Content `
            -LiteralPath (Join-Path $MetadataRoot "git_diff_stat.txt") `
            -Encoding utf8

    git diff -- `
        src/signalforge/backtesting/historical_strategy_quote_outcome_rows_builder.py `
        src/signalforge/engines/strategy_selection/leg_selection.py `
        src/signalforge/engines/strategy_selection/repaired_historical_strategy_candidates_v13_v21.py `
        src/signalforge/engines/strategy_selection/term_structure_candidate_augmentation.py |
        Set-Content `
            -LiteralPath (Join-Path $MetadataRoot "git_diff_modified_sources.patch") `
            -Encoding utf8

    & ".venv\Scripts\python.exe" --version 2>&1 |
        Set-Content `
            -LiteralPath (Join-Path $MetadataRoot "python_version.txt") `
            -Encoding utf8

    $Stage16Rows = Join-Path $Root (
        "artifacts\hs16_20260717T022442Z\stage16_shadow\" +
        "signalforge_historical_strategy_leg_selection_rows.jsonl"
    )

    if (Test-Path -LiteralPath $Stage16Rows -PathType Leaf) {
        $Lines = Get-Content -LiteralPath $Stage16Rows
        $Sample = @()

        if ($Lines.Count -le 40) {
            $Sample = $Lines
        }
        else {
            $Sample += $Lines | Select-Object -First 20
            $Sample += $Lines | Select-Object -Last 20
        }

        $Sample |
            Set-Content `
                -LiteralPath (Join-Path $MetadataRoot "stage16_rows_sample.jsonl") `
                -Encoding utf8
    }

    $BaselineStage17Rows = Join-Path $Root (
        "artifacts\hb17_20260717T001257Z\17\" +
        "signalforge_historical_strategy_quote_outcome_rows.jsonl"
    )

    if (Test-Path -LiteralPath $BaselineStage17Rows -PathType Leaf) {
        $Lines = Get-Content -LiteralPath $BaselineStage17Rows
        $Sample = @()

        if ($Lines.Count -le 40) {
            $Sample = $Lines
        }
        else {
            $Sample += $Lines | Select-Object -First 20
            $Sample += $Lines | Select-Object -Last 20
        }

        $Sample |
            Set-Content `
                -LiteralPath (Join-Path $MetadataRoot "baseline_stage17_rows_sample.jsonl") `
                -Encoding utf8
    }

    $BaselineStage18Rows = Join-Path $Root (
        "artifacts\hb17_20260717T001257Z\18\" +
        "signalforge_walk_forward_expectancy_rows.jsonl"
    )

    if (Test-Path -LiteralPath $BaselineStage18Rows -PathType Leaf) {
        $Lines = Get-Content -LiteralPath $BaselineStage18Rows
        $Sample = @()

        if ($Lines.Count -le 40) {
            $Sample = $Lines
        }
        else {
            $Sample += $Lines | Select-Object -First 20
            $Sample += $Lines | Select-Object -Last 20
        }

        $Sample |
            Set-Content `
                -LiteralPath (Join-Path $MetadataRoot "baseline_stage18_rows_sample.jsonl") `
                -Encoding utf8
    }

    $Inventory = Get-ChildItem `
        -LiteralPath $BundleRoot `
        -Recurse `
        -File |
        ForEach-Object {
            [pscustomobject]@{
                relative_path = $_.FullName.Substring($BundleRoot.Length + 1)
                size_bytes = $_.Length
                sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $_.FullName).Hash.ToLowerInvariant()
            }
        }

    $Inventory |
        ConvertTo-Json -Depth 5 |
        Set-Content `
            -LiteralPath (Join-Path $MetadataRoot "bundle_inventory.json") `
            -Encoding utf8

    if (Test-Path -LiteralPath $ZipPath) {
        Remove-Item -LiteralPath $ZipPath -Force
    }

    Compress-Archive `
        -LiteralPath $BundleRoot `
        -DestinationPath $ZipPath `
        -CompressionLevel Optimal

    if (-not (Test-Path -LiteralPath $ZipPath -PathType Leaf)) {
        throw "Handoff zip was not created."
    }

    Write-Host "`n--- SignalForge handoff bundle ready ---"
    Write-Host "Folder: $BundleRoot"
    Write-Host "Zip:    $ZipPath"
    Write-Host "Bytes:  $((Get-Item -LiteralPath $ZipPath).Length)"
    Write-Host "`nUpload that zip here. No repository files were modified."
}
