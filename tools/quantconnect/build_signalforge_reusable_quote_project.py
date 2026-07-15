#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import base64
import gzip
import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any


PAYLOAD_SLOT_COUNT = 6
PAYLOAD_PART_CHARACTERS = 24000
PAYLOAD_MODULE_PREFIX = "sf_option_quote_payload_"


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(
        path.read_text(
            encoding="utf-8",
        )
    )

    if not isinstance(value, dict):
        raise ValueError(
            f"Expected JSON object: {path}"
        )

    return value


def payload_module_name(index: int) -> str:
    return (
        PAYLOAD_MODULE_PREFIX
        + str(index).zfill(4)
    )


def transform_working_main(
    source: str,
    *,
    campaign_run_id: str,
) -> str:
    import_pattern = re.compile(
        r"^from sf_option_quote_pilot_payload_\d+ "
        r"import PART as _SF_PILOT_PAYLOAD_\d+\s*$",
        re.MULTILINE,
    )

    imports = "\n".join(
        (
            f"from {payload_module_name(index)} "
            f"import PART as _SF_PAYLOAD_{index:04d}"
        )
        for index in range(
            PAYLOAD_SLOT_COUNT
        )
    )

    source, import_count = (
        import_pattern.subn(
            imports,
            source,
            count=1,
        )
    )

    if import_count != 1:
        raise RuntimeError(
            "Could not replace the working payload "
            "import block."
        )

    source = import_pattern.sub(
        "",
        source,
    )

    source, batch_id_count = re.subn(
        r"^BATCH_ID\s*=\s*.+$",
        "BATCH_ID = None",
        source,
        count=1,
        flags=re.MULTILINE,
    )

    if batch_id_count != 1:
        raise RuntimeError(
            "Could not replace BATCH_ID."
        )

    source, run_id_count = re.subn(
        r"^RUN_ID\s*=\s*.+$",
        f"RUN_ID = {campaign_run_id!r}",
        source,
        count=1,
        flags=re.MULTILINE,
    )

    if run_id_count != 1:
        raise RuntimeError(
            "Could not replace RUN_ID."
        )

    payload_list_pattern = re.compile(
        r'BATCH_PAYLOAD_B64\s*=\s*""\.join\(\[\s*(.*?)\]\)',
        re.DOTALL,
    )

    payload_references = "\n".join(
        f"    _SF_PAYLOAD_{index:04d},"
        for index in range(
            PAYLOAD_SLOT_COUNT
        )
    )

    replacement = (
        'BATCH_PAYLOAD_B64 = "".join([\n'
        + payload_references
        + "\n])"
    )

    source, payload_list_count = (
        payload_list_pattern.subn(
            replacement,
            source,
            count=1,
        )
    )

    if payload_list_count != 1:
        raise RuntimeError(
            "Could not replace BATCH_PAYLOAD_B64 "
            "references."
        )

    class_marker = (
        "\n\nclass SignalForgeExactOptionQuotePilot"
    )

    if class_marker not in source:
        raise RuntimeError(
            "Could not locate the algorithm class marker."
        )

    assignment = (
        "\n\nBATCH_ID = str("
        "BATCH.get(\"batch_id\") or \"\""
        ")\n"
    )

    source = source.replace(
        class_marker,
        assignment + class_marker,
        1,
    )

    compile(
        source,
        "<stable_quantconnect_main>",
        "exec",
    )

    if len(source) >= 64000:
        raise RuntimeError(
            "Stable main.py exceeds the QuantConnect "
            f"limit: {len(source)} characters."
        )

    required_fragments = (
        "History[QuoteBar]",
        "RemoveSecurity",
        "ObjectStore.Save",
        "timedelta(days=1)",
    )

    missing = [
        fragment
        for fragment in required_fragments
        if fragment not in source
    ]

    if missing:
        raise RuntimeError(
            "Working main.py is missing required "
            "fragments: "
            + ", ".join(missing)
        )

    return source


def encode_batch(
    batch: dict[str, Any],
) -> tuple[bytes, bytes, str, list[str]]:
    raw = json.dumps(
        batch,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    compressed = gzip.compress(
        raw,
        compresslevel=9,
    )

    encoded = base64.b64encode(
        compressed
    ).decode("ascii")

    maximum_characters = (
        PAYLOAD_SLOT_COUNT
        * PAYLOAD_PART_CHARACTERS
    )

    if len(encoded) > maximum_characters:
        raise RuntimeError(
            "Batch payload exceeds fixed slot capacity: "
            f"{len(encoded)} > {maximum_characters}"
        )

    parts = [
        encoded[
            index * PAYLOAD_PART_CHARACTERS:
            (index + 1) * PAYLOAD_PART_CHARACTERS
        ]
        for index in range(
            PAYLOAD_SLOT_COUNT
        )
    ]

    decoded = gzip.decompress(
        base64.b64decode(
            "".join(parts)
        )
    )

    if decoded != raw:
        raise RuntimeError(
            "Payload round-trip validation failed."
        )

    return raw, compressed, encoded, parts


def write_payload_set(
    *,
    output_dir: Path,
    parts: list[str],
) -> list[dict[str, Any]]:
    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    inventory = []

    for index, part in enumerate(parts):
        module_name = payload_module_name(
            index
        )
        path = (
            output_dir
            / f"{module_name}.py"
        )

        content = (
            "PART = "
            + repr(part)
            + "\n"
        )

        path.write_text(
            content,
            encoding="utf-8",
        )

        ast.parse(
            content,
            filename=str(path),
        )

        inventory.append({
            "slot_index": index,
            "module_name": module_name,
            "path": str(path),
            "payload_characters": len(part),
            "file_characters": len(content),
            "under_64000": (
                len(content) < 64000
            ),
        })

    return inventory


def build_reusable_project(
    *,
    batch_manifest_path: Path,
    working_main_path: Path,
    output_dir: Path,
    campaign_run_id: str,
) -> dict[str, Any]:
    manifest = load_json(
        batch_manifest_path
    )

    if not manifest.get("is_ready"):
        raise RuntimeError(
            "Input batch manifest is not ready."
        )

    inventory = (
        manifest.get("batch_inventory")
        or []
    )

    if not inventory:
        raise RuntimeError(
            "Input batch manifest has no batches."
        )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    stable_project_dir = (
        output_dir
        / "stable_project"
    )
    batch_payload_root = (
        output_dir
        / "batch_payloads"
    )

    stable_project_dir.mkdir(
        parents=True,
        exist_ok=True,
    )
    batch_payload_root.mkdir(
        parents=True,
        exist_ok=True,
    )

    working_source = (
        working_main_path.read_text(
            encoding="utf-8",
        )
    )

    stable_main = transform_working_main(
        working_source,
        campaign_run_id=campaign_run_id,
    )

    stable_main_path = (
        stable_project_dir
        / "main.py"
    )
    stable_main_path.write_text(
        stable_main,
        encoding="utf-8",
    )

    generated_batches = []

    for item in inventory:
        batch_id = str(
            item.get("batch_id")
            or ""
        )

        if not batch_id:
            raise RuntimeError(
                "Batch inventory row has no batch_id."
            )

        batch_path = Path(
            str(
                item.get("json_path")
                or ""
            )
        )

        if not batch_path.exists():
            raise FileNotFoundError(
                f"Missing batch JSON: {batch_path}"
            )

        batch = load_json(
            batch_path
        )

        if (
            str(batch.get("batch_id") or "")
            != batch_id
        ):
            raise RuntimeError(
                "Batch id mismatch for "
                f"{batch_path}"
            )

        (
            raw,
            compressed,
            encoded,
            parts,
        ) = encode_batch(batch)

        payload_dir = (
            batch_payload_root
            / batch_id
        )

        payload_inventory = write_payload_set(
            output_dir=payload_dir,
            parts=parts,
        )

        batch_summary = {
            "batch_id": batch_id,
            "source_mode": batch.get(
                "source_mode"
            ),
            "request_count": int(
                batch.get("request_count")
                or 0
            ),
            "contract_count": int(
                batch.get("contract_count")
                or 0
            ),
            "batch_json_path": str(
                batch_path
            ),
            "payload_dir": str(
                payload_dir
            ),
            "raw_bytes": len(raw),
            "compressed_bytes": len(
                compressed
            ),
            "encoded_characters": len(
                encoded
            ),
            "compressed_sha256": (
                hashlib.sha256(
                    compressed
                ).hexdigest()
            ),
            "payload_slot_count": (
                PAYLOAD_SLOT_COUNT
            ),
            "nonempty_payload_slot_count": sum(
                1
                for part in parts
                if part
            ),
            "payload_inventory": (
                payload_inventory
            ),
        }

        (
            payload_dir
            / "payload_manifest.json"
        ).write_text(
            json.dumps(
                batch_summary,
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )

        generated_batches.append(
            batch_summary
        )

    first_batch = generated_batches[0]
    first_payload_dir = Path(
        first_batch["payload_dir"]
    )

    for index in range(
        PAYLOAD_SLOT_COUNT
    ):
        name = (
            payload_module_name(index)
            + ".py"
        )

        shutil.copy2(
            first_payload_dir / name,
            stable_project_dir / name,
        )

    file_inventory = []

    for path in sorted(
        stable_project_dir.glob("*.py")
    ):
        characters = len(
            path.read_text(
                encoding="utf-8",
            )
        )

        file_inventory.append({
            "name": path.name,
            "path": str(path),
            "characters": characters,
            "under_64000": (
                characters < 64000
            ),
        })

    summary = {
        "adapter_type": (
            "signalforge_reusable_exact_quote_"
            "project_builder"
        ),
        "artifact_type": (
            "signalforge_reusable_exact_quote_"
            "project_manifest"
        ),
        "is_ready": (
            len(generated_batches)
            == int(
                manifest.get("batch_count")
                or 0
            )
            and all(
                row["under_64000"]
                for row in file_inventory
            )
        ),
        "campaign_run_id": campaign_run_id,
        "batch_count": len(
            generated_batches
        ),
        "contract_count": sum(
            row["contract_count"]
            for row in generated_batches
        ),
        "stable_project_dir": str(
            stable_project_dir
        ),
        "stable_main_path": str(
            stable_main_path
        ),
        "payload_slot_count": (
            PAYLOAD_SLOT_COUNT
        ),
        "payload_part_characters": (
            PAYLOAD_PART_CHARACTERS
        ),
        "initial_batch_id": (
            first_batch["batch_id"]
        ),
        "file_inventory": (
            file_inventory
        ),
        "batches": generated_batches,
        "canonical_mutation_policy": "none",
    }

    summary_path = (
        output_dir
        / "signalforge_reusable_exact_quote_"
        "project_manifest.json"
    )

    summary_path.write_text(
        json.dumps(
            summary,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    summary["summary_path"] = str(
        summary_path
    )

    return summary


def main() -> None:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--batch-manifest",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--working-main",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        type=Path,
    )
    parser.add_argument(
        "--campaign-run-id",
        required=True,
    )

    args = parser.parse_args()

    summary = build_reusable_project(
        batch_manifest_path=(
            args.batch_manifest
        ),
        working_main_path=(
            args.working_main
        ),
        output_dir=args.output_dir,
        campaign_run_id=(
            args.campaign_run_id
        ),
    )

    compact = {
        "is_ready": summary["is_ready"],
        "campaign_run_id": (
            summary["campaign_run_id"]
        ),
        "batch_count": summary[
            "batch_count"
        ],
        "contract_count": summary[
            "contract_count"
        ],
        "stable_project_dir": summary[
            "stable_project_dir"
        ],
        "payload_slot_count": summary[
            "payload_slot_count"
        ],
        "initial_batch_id": summary[
            "initial_batch_id"
        ],
        "file_inventory": summary[
            "file_inventory"
        ],
        "summary_path": summary[
            "summary_path"
        ],
        "canonical_mutation_policy": (
            summary[
                "canonical_mutation_policy"
            ]
        ),
    }

    print(json.dumps(
        compact,
        indent=2,
        sort_keys=True,
    ))

    if not summary["is_ready"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
