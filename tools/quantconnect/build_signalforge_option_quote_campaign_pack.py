#!/usr/bin/env python3
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(
        path.read_text(
            encoding="utf-8",
        )
    )

    if not isinstance(value, dict):
        raise RuntimeError(
            f"Expected JSON object: {path}"
        )

    return value


def normalize_date(value: Any) -> str:
    return str(value or "").strip()[:10]


def normalize_symbol(value: Any) -> str:
    return str(value or "").strip().upper()


def exact_key(contract: dict[str, Any]) -> str:
    return str(
        contract.get("exact_key")
        or ""
    ).strip()


def resolve_batch_path(
    *,
    manifest_path: Path,
    raw_path: Any,
) -> Path:
    path = Path(
        str(raw_path or "")
    )

    if path.exists():
        return path

    candidate = (
        manifest_path.parent
        / path
    )

    if candidate.exists():
        return candidate

    candidate = (
        manifest_path.parent.parent
        / path
    )

    if candidate.exists():
        return candidate

    raise FileNotFoundError(
        f"Could not resolve batch JSON path: {path}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Build one date-driven SignalForge exact "
            "option quote campaign pack from normalized "
            "request batches."
        )
    )

    parser.add_argument(
        "--campaign-plan",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--request-batch-manifest",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--object-store-key",
        default=(
            "signalforge/input/"
            "option_quote_refresh_campaign.json.gz"
        ),
    )
    parser.add_argument(
        "--compression-level",
        type=int,
        default=9,
    )

    args = parser.parse_args()

    if not 1 <= args.compression_level <= 9:
        raise RuntimeError(
            "--compression-level must be between 1 "
            "and 9."
        )

    plan = read_json(
        args.campaign_plan
    )

    if plan.get("is_ready") is not True:
        raise RuntimeError(
            "Campaign plan is not ready."
        )

    selected_dates = [
        normalize_date(value)
        for value in (
            plan.get("selected_dates")
            or []
        )
        if normalize_date(value)
    ]

    selected_date_set = set(
        selected_dates
    )

    if not selected_dates:
        raise RuntimeError(
            "Campaign plan has no selected dates."
        )

    batch_manifest = read_json(
        args.request_batch_manifest
    )

    if batch_manifest.get("is_ready") is not True:
        raise RuntimeError(
            "Request batch manifest is not ready."
        )

    batch_inventory = (
        batch_manifest.get("batch_inventory")
        or []
    )

    if not batch_inventory:
        raise RuntimeError(
            "Request batch manifest has no batch "
            "inventory."
        )

    grouped_contracts: dict[
        tuple[str, str],
        list[dict[str, Any]],
    ] = defaultdict(list)

    source_batch_ids = []
    source_request_count = 0
    excluded_request_count = 0
    excluded_contract_count = 0
    malformed_request_count = 0

    for inventory_row in batch_inventory:
        batch_id = str(
            inventory_row.get("batch_id")
            or ""
        )

        batch_path = resolve_batch_path(
            manifest_path=(
                args.request_batch_manifest
            ),
            raw_path=inventory_row.get(
                "json_path"
            ),
        )

        batch = read_json(
            batch_path
        )

        actual_batch_id = str(
            batch.get("batch_id")
            or ""
        )

        if (
            batch_id
            and actual_batch_id
            and batch_id != actual_batch_id
        ):
            raise RuntimeError(
                "Batch ID mismatch: "
                f"inventory={batch_id} "
                f"json={actual_batch_id}"
            )

        source_batch_ids.append(
            actual_batch_id or batch_id
        )

        for request in (
            batch.get("requests")
            or []
        ):
            source_request_count += 1

            quote_date = normalize_date(
                request.get("quote_date")
            )
            symbol = normalize_symbol(
                request.get("symbol")
                or request.get(
                    "underlying_symbol"
                )
            )
            contracts = (
                request.get("contracts")
                or []
            )

            if (
                not quote_date
                or not symbol
                or not isinstance(
                    contracts,
                    list,
                )
            ):
                malformed_request_count += 1
                continue

            if quote_date not in selected_date_set:
                excluded_request_count += 1
                excluded_contract_count += len(
                    contracts
                )
                continue

            grouped_contracts[
                (quote_date, symbol)
            ].extend(
                contract
                for contract in contracts
                if isinstance(
                    contract,
                    dict,
                )
            )

    if malformed_request_count:
        raise RuntimeError(
            "Malformed normalized requests found: "
            f"{malformed_request_count}"
        )

    requests = []
    all_exact_keys = []
    date_contract_counts = Counter()
    symbol_contract_counts = Counter()

    for request_index, (
        quote_date,
        symbol,
    ) in enumerate(
        sorted(grouped_contracts),
        start=1,
    ):
        contracts = grouped_contracts[
            (quote_date, symbol)
        ]

        contracts.sort(
            key=lambda row: (
                normalize_date(
                    row.get("expiration")
                ),
                float(
                    row.get("strike")
                    or 0
                ),
                str(
                    row.get("option_right")
                    or ""
                ).lower(),
                str(
                    row.get("occ_symbol")
                    or row.get(
                        "option_symbol"
                    )
                    or ""
                ),
                exact_key(row),
            )
        )

        request_exact_keys = [
            exact_key(contract)
            for contract in contracts
        ]

        blank_request_keys = [
            index
            for index, value in enumerate(
                request_exact_keys
            )
            if not value
        ]

        if blank_request_keys:
            raise RuntimeError(
                "Normalized contracts contain blank "
                "exact keys for "
                f"{quote_date} {symbol}: "
                f"{len(blank_request_keys)}"
            )

        all_exact_keys.extend(
            request_exact_keys
        )

        date_contract_counts[
            quote_date
        ] += len(contracts)

        symbol_contract_counts[
            symbol
        ] += len(contracts)

        requests.append({
            "request_id": (
                "signalforge_option_quote_campaign_"
                + str(request_index).zfill(6)
            ),
            "quote_date": quote_date,
            "symbol": symbol,
            "contract_count": len(
                contracts
            ),
            "contracts": contracts,
        })

    exact_key_counts = Counter(
        all_exact_keys
    )

    duplicate_exact_keys = sorted([
        key
        for key, count
        in exact_key_counts.items()
        if count > 1
    ])

    if duplicate_exact_keys:
        raise RuntimeError(
            "Campaign contains duplicate exact keys: "
            f"{len(duplicate_exact_keys)}. "
            f"Sample: {duplicate_exact_keys[:10]}"
        )

    expected_contract_count = int(
        plan.get(
            "selected_contract_count"
        )
        or 0
    )

    contract_count = len(
        all_exact_keys
    )

    if contract_count != expected_contract_count:
        raise RuntimeError(
            "Campaign contract count does not match "
            "the date plan. "
            f"expected={expected_contract_count} "
            f"actual={contract_count}"
        )

    missing_selected_dates = [
        quote_date
        for quote_date in selected_dates
        if date_contract_counts[
            quote_date
        ] <= 0
    ]

    if missing_selected_dates:
        raise RuntimeError(
            "Selected dates have no normalized "
            "contracts: "
            + ", ".join(
                missing_selected_dates
            )
        )

    campaign_id = str(
        plan.get("campaign_id")
        or "signalforge_option_quote_refresh"
    )

    campaign = {
        "adapter_type": (
            "signalforge_exact_option_quote_"
            "campaign_pack"
        ),
        "artifact_type": (
            "signalforge_exact_option_quote_"
            "campaign"
        ),
        "schema_version": "1.0",
        "is_ready": True,
        "batch_id": campaign_id,
        "campaign_id": campaign_id,
        "source_mode": (
            "repair"
            if "repair" in campaign_id.lower()
            else "refresh"
        ),
        "selection_mode": plan.get(
            "selection_mode"
        ),
        "selected_start_date": (
            selected_dates[0]
        ),
        "selected_end_date": (
            selected_dates[-1]
        ),
        "selected_period_count": len(
            selected_dates
        ),
        "selected_dates": selected_dates,
        "request_count": len(
            requests
        ),
        "contract_count": contract_count,
        "clear_object_store_on_start": False,
        "requests": requests,
    }

    raw = json.dumps(
        campaign,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    compressed = gzip.compress(
        raw,
        compresslevel=args.compression_level,
    )

    raw_sha256 = hashlib.sha256(
        raw
    ).hexdigest()

    compressed_sha256 = hashlib.sha256(
        compressed
    ).hexdigest()

    args.output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    campaign_path = (
        args.output_dir
        / "signalforge_option_quote_"
        "refresh_campaign.json.gz"
    )

    campaign_path.write_bytes(
        compressed
    )

    reloaded = json.loads(
        gzip.decompress(
            campaign_path.read_bytes()
        ).decode("utf-8")
    )

    if reloaded != campaign:
        raise RuntimeError(
            "Campaign pack round-trip validation "
            "failed."
        )

    storage_projection = (
        plan.get("storage_projection")
        or {}
    )

    guarded_output_bytes = int(
        storage_projection.get(
            "guarded_projection_bytes"
        )
        or 0
    )

    existing_store_bytes = int(
        (
            plan.get("calibration")
            or {}
        ).get(
            "existing_object_store_bytes"
        )
        or 0
    )

    working_ceiling_bytes = int(
        (
            plan.get("calibration")
            or {}
        ).get(
            "working_ceiling_bytes"
        )
        or 0
    )

    projected_total_with_input = (
        existing_store_bytes
        + len(compressed)
        + guarded_output_bytes
    )

    manifest = {
        "adapter_type": (
            "signalforge_exact_option_quote_"
            "campaign_pack_builder"
        ),
        "artifact_type": (
            "signalforge_exact_option_quote_"
            "campaign_pack_manifest"
        ),
        "is_ready": (
            contract_count
            == expected_contract_count
            and not duplicate_exact_keys
            and (
                working_ceiling_bytes <= 0
                or projected_total_with_input
                <= working_ceiling_bytes
            )
        ),
        "campaign_id": campaign_id,
        "object_store_key": (
            args.object_store_key
        ),
        "selection_mode": plan.get(
            "selection_mode"
        ),
        "selected_start_date": (
            selected_dates[0]
        ),
        "selected_end_date": (
            selected_dates[-1]
        ),
        "selected_period_count": len(
            selected_dates
        ),
        "selected_dates": selected_dates,
        "request_count": len(
            requests
        ),
        "contract_count": contract_count,
        "unique_exact_key_count": len(
            exact_key_counts
        ),
        "duplicate_exact_key_count": len(
            duplicate_exact_keys
        ),
        "date_count": len(
            date_contract_counts
        ),
        "symbol_count": len(
            symbol_contract_counts
        ),
        "source_batch_count": len(
            source_batch_ids
        ),
        "source_request_count": (
            source_request_count
        ),
        "excluded_request_count": (
            excluded_request_count
        ),
        "excluded_contract_count": (
            excluded_contract_count
        ),
        "raw_json_bytes": len(raw),
        "compressed_bytes": len(
            compressed
        ),
        "compression_ratio": (
            len(compressed) / len(raw)
            if raw
            else None
        ),
        "raw_sha256": raw_sha256,
        "compressed_sha256": (
            compressed_sha256
        ),
        "storage_projection": {
            "campaign_input_bytes": len(
                compressed
            ),
            "guarded_output_bytes": (
                guarded_output_bytes
            ),
            "existing_object_store_bytes": (
                existing_store_bytes
            ),
            "projected_total_with_input_bytes": (
                projected_total_with_input
            ),
            "working_ceiling_bytes": (
                working_ceiling_bytes
            ),
            "storage_headroom_bytes": (
                working_ceiling_bytes
                - projected_total_with_input
                if working_ceiling_bytes
                else None
            ),
            "is_within_storage_limit": (
                True
                if working_ceiling_bytes <= 0
                else (
                    projected_total_with_input
                    <= working_ceiling_bytes
                )
            ),
        },
        "date_contract_counts": dict(
            sorted(
                date_contract_counts.items()
            )
        ),
        "paths": {
            "campaign_path": str(
                campaign_path
            ),
        },
        "canonical_mutation_policy": "none",
    }

    manifest_path = (
        args.output_dir
        / "signalforge_option_quote_"
        "refresh_campaign_pack_manifest.json"
    )

    manifest["paths"][
        "manifest_path"
    ] = str(manifest_path)

    manifest_path.write_text(
        json.dumps(
            manifest,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    print(
        "SF_OPTION_QUOTE_CAMPAIGN_PACK_BEGIN"
    )

    print(json.dumps(
        manifest,
        indent=2,
        sort_keys=True,
    ))

    print(
        "SF_OPTION_QUOTE_CAMPAIGN_PACK_END"
    )

    if not manifest["is_ready"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
