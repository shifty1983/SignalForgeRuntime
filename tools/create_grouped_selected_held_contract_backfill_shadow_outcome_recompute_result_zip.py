from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-dir", required=True)
    parser.add_argument("--output-zip", required=True)
    args = parser.parse_args()

    source_dir = Path(args.source_dir).resolve()
    output_zip = Path(args.output_zip).resolve()
    output_zip.parent.mkdir(parents=True, exist_ok=True)

    files = [
        path
        for path in sorted(source_dir.rglob("*"))
        if path.is_file()
    ]
    manifest = {
        "artifact_type":
            "signalforge_grouped_selected_held_contract_"
            "backfill_shadow_outcome_recompute_results",
        "files": [
            {
                "relative_path":
                    path.relative_to(source_dir).as_posix(),
                "bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
            for path in files
        ],
    }
    manifest_path = source_dir / "artifact_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )

    files = [
        path
        for path in sorted(source_dir.rglob("*"))
        if path.is_file()
    ]
    with zipfile.ZipFile(
        output_zip,
        "w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=9,
    ) as archive:
        for path in files:
            archive.write(
                path,
                path.relative_to(source_dir),
            )

    print(f"created: {output_zip}")
    print(f"sha256: {sha256(output_zip)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
