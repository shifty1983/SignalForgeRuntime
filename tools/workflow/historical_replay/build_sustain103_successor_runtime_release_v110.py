"""Build a v110 successor from the accepted v109 snapshot and bounded v110 adapter."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(os.environ.get("SUSTAIN103_V110_BUILD_DIR",
    str(ROOT / "artifacts/current_run/sustain103_june27_successor_runtime_release_v110_candidate"))).resolve()
V109 = ROOT / "artifacts/current_run/sustain103_june27_successor_runtime_release_v109_candidate"
PREDECESSOR_ZIP = V109 / "sustain103_june27_successor_runtime_release_v109.zip"
PREFIX_PROOF = ROOT / "artifacts/current_run/sustain103_june27_successor_runtime_release_v108_final/accepted_prefix_physical_proof_v100.json"
GUIDE = ROOT / "docs/recovery/sustain103_june27_successor_runtime_release_v110.md"
ADDITIONAL_RUNTIME = (
    "tools/workflow/governance/signalforge_admin_registry_successor_v106.py",
    "tools/workflow/historical_replay/sustain103_successor_runtime_release_resolver_v110.py",
    "tools/workflow/historical_replay/sustain103_june27_one_date_successor_v110.py",
)
QUALIFICATION_FILES = (
    "tools/workflow/historical_replay/build_sustain103_successor_runtime_release_v110.py",
    "tests/test_sustain103_june27_postv109_prepare_v110.py",
    "tests/test_sustain103_v110_release_acceptance.py",
    "docs/recovery/sustain103_june27_successor_runtime_release_v110.md",
)


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def sha_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha(path: Path) -> str:
    return sha_bytes(Path(path).read_bytes())


def write_json(path: Path, value) -> None:
    path.write_bytes(canonical(value) + b"\n")


def main() -> int:
    if OUT.exists():
        raise SystemExit(f"candidate output already exists; preserving it: {OUT}")
    predecessor = json.loads((V109 / "release_manifest_v109.json").read_text(encoding="utf-8"))
    predecessor_inventory = json.loads((V109 / "source_inventory_v109.json").read_text(encoding="utf-8"))
    with zipfile.ZipFile(PREDECESSOR_ZIP, "r") as old:
        bad = old.testzip()
        if bad:
            raise SystemExit(f"accepted v109 ZIP integrity failure: {bad}")
        snapshot = {}
        for relative, expected in predecessor["runtime_sources"].items():
            member = "snapshot/" + relative
            payload = old.read(member)
            if sha_bytes(payload) != expected:
                raise SystemExit(f"accepted v109 snapshot mismatch: {relative}")
            current = ROOT / relative
            if current.is_symlink() or not current.is_file() or sha(current) != expected:
                raise SystemExit(f"installed v109 source changed; stop for reconciliation: {relative}")
            snapshot[relative] = payload
    if {row["path"]: row["sha256"] for row in predecessor_inventory["sources"]} != predecessor["runtime_sources"]:
        raise SystemExit("accepted v109 inventory/manifest mismatch")

    runtime = dict(predecessor["runtime_sources"])
    for relative in ADDITIONAL_RUNTIME:
        path = ROOT / relative
        if path.is_symlink() or not path.is_file():
            raise SystemExit(f"v110 runtime source missing or linked: {relative}")
        payload = path.read_bytes()
        snapshot[relative] = payload
        runtime[relative] = sha_bytes(payload)
    prefix_sha = sha(PREFIX_PROOF)
    if prefix_sha != "0e9602fcdf4f0365b348465f7f402c1dda605f81f151aca93af9e1f158c0a04a":
        raise SystemExit("accepted prefix proof hash mismatch")
    inventory = {"format": "SUSTAIN103_SUCCESSOR_RUNTIME_SOURCE_INVENTORY_V110",
        "source_count": len(runtime), "sources": [{"path": key, "sha256": runtime[key]} for key in sorted(runtime)],
        "predecessor_inventory_sha256": sha(V109 / "source_inventory_v109.json"),
        "historical_source_map_sha256": predecessor["historical_source_map_sha256"]}
    release = {
        "format": "SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE_V110",
        "release_number": 110, "release_id": "sustain103-june27-successor-runtime-v110",
        "predecessor_release": {"release_id": predecessor["release_id"],
            "release_zip_sha256": sha(PREDECESSOR_ZIP),
            "release_manifest_sha256": sha(V109 / "release_manifest_v109.json")},
        "historical_source_map_sha256": predecessor["historical_source_map_sha256"],
        "runtime_sources": {key: runtime[key] for key in sorted(runtime)},
        "accepted_prefix": {"proof_sha256": prefix_sha, "accepted_date_count": 443,
            "source_identity_count": 73, "through": "2023-06-26", "successor_owns_outputs": False},
        "scope": {"batch_id": "sustain103-june27-canary", "dates": ["2023-06-27"],
            "max_dates": 1, "exception_attempt_id": "7762ceaa377644fd9b4ecda9a03e4f00",
            "original_failed_attempt_id": "b6d0a70da88a4888903ee5d6734b9158",
            "stop_before": "2023-06-28"},
        "authority": {"production": False, "permit_issuance": False, "lease_activation": False,
            "worker_launch": False, "reconstruction": False, "publication": False, "continuation": False},
    }
    OUT.mkdir(parents=True)
    manifest_path = OUT / "release_manifest_v110.json"
    inventory_path = OUT / "source_inventory_v110.json"
    qualification_inventory_path = OUT / "qualification_source_inventory_v110.json"
    write_json(manifest_path, release)
    write_json(inventory_path, inventory)
    qualification_sources = []
    for relative in QUALIFICATION_FILES:
        path = ROOT / relative
        if path.is_symlink() or not path.is_file():
            raise SystemExit(f"qualification source missing or linked: {relative}")
        qualification_sources.append({"path": relative, "sha256": sha(path)})
    write_json(qualification_inventory_path, {"format": "SUSTAIN103_V110_QUALIFICATION_SOURCE_INVENTORY_V100",
        "source_count": len(qualification_sources), "sources": qualification_sources})

    payload: dict[str, bytes] = {"snapshot/" + key: value for key, value in snapshot.items()}
    payload["release/release_manifest_v110.json"] = manifest_path.read_bytes()
    payload["release/source_inventory_v110.json"] = inventory_path.read_bytes()
    payload["release/accepted_prefix_physical_proof_v100.json"] = PREFIX_PROOF.read_bytes()
    payload["release/RECOVERY.md"] = GUIDE.read_bytes()
    payload["qualification/qualification_source_inventory_v110.json"] = qualification_inventory_path.read_bytes()
    payload["predecessor/sustain103_june27_successor_runtime_release_v109.zip"] = PREDECESSOR_ZIP.read_bytes()
    for row in qualification_sources:
        relative = row["path"]
        if relative.startswith("tests/") or relative.startswith("tools/"):
            payload["qualification/sources/" + relative] = (ROOT / relative).read_bytes()
    package = {"format": "SUSTAIN103_SUCCESSOR_RELEASE_PACKAGE_MANIFEST_V110",
        "release_manifest_sha256": sha(manifest_path),
        "payload_sha256": {key: sha_bytes(payload[key]) for key in sorted(payload)}}
    package_path = OUT / "package_manifest.json"
    write_json(package_path, package)
    zip_path = OUT / "sustain103_june27_successor_runtime_release_v110.zip"
    members = {**payload, "package_manifest.json": package_path.read_bytes()}
    with zipfile.ZipFile(zip_path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(members):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            info.create_system = 0
            archive.writestr(info, members[name], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(zip_path, "r") as archive:
        if archive.testzip():
            raise SystemExit("v110 package ZIP integrity failure")
        if json.loads(archive.read("package_manifest.json")) != package:
            raise SystemExit("v110 embedded package manifest mismatch")
        for relative, expected in runtime.items():
            member = "snapshot/" + relative
            if member not in archive.namelist() or sha_bytes(archive.read(member)) != expected:
                raise SystemExit(f"v110 runtime snapshot mismatch: {relative}")
    result = {"decision": "SUSTAIN103_V110_CANDIDATE_PACKAGED_NOT_ACCEPTED",
        "release_zip": str(zip_path.relative_to(ROOT)).replace("\\", "/"),
        "release_zip_sha256": sha(zip_path), "release_manifest_sha256": sha(manifest_path),
        "package_manifest_sha256": sha(package_path), "source_inventory_sha256": sha(inventory_path),
        "runtime_source_count": len(runtime), "qualification_source_inventory_sha256": sha(qualification_inventory_path),
        "qualification_source_count": len(qualification_sources), "payload_count": len(payload),
        "accepted_prefix_proof_sha256": prefix_sha, "predecessor_release_zip_sha256": sha(PREDECESSOR_ZIP),
        "production_authority_granted": False}
    write_json(OUT / "package_build_report_v110.json", result)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
