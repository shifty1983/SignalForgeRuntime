"""Build the immutable v109 candidate from the accepted v108 snapshot."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import zipfile


ROOT = Path(__file__).resolve().parents[3]
OUT = Path(os.environ.get("SUSTAIN103_V109_BUILD_DIR",
    str(ROOT / "artifacts/current_run/sustain103_june27_successor_runtime_release_v109_candidate"))).resolve()
V108 = ROOT / "artifacts/current_run/sustain103_june27_successor_runtime_release_v108_final"
ZIP_NAME = "sustain103_june27_successor_runtime_release_v109.zip"
PREFIX_PROOF = V108 / "accepted_prefix_physical_proof_v100.json"
PREDECESSOR_ZIP = V108 / "sustain103_june27_successor_runtime_release_v108.zip"
GUIDE = ROOT / "docs/recovery/sustain103_june27_successor_runtime_release_v109.md"
ADDITIONAL_RUNTIME = (
    "tools/workflow/governance/signalforge_admin_registry_successor_v105.py",
    "tools/workflow/historical_replay/capacity_capped_production_recovery_batch_v101.py",
    "tools/workflow/historical_replay/sustain103_successor_runtime_release_resolver_v109.py",
    "tools/workflow/historical_replay/sustain103_inherited_certificate_resolution_candidate_v100.py",
)
QUALIFICATION_FILES = (
    "tools/workflow/historical_replay/build_sustain103_successor_runtime_release_v109.py",
    "tests/test_sustain103_admin_registry_successor_v105.py",
    "tests/test_sustain103_inherited_certificate_resolution_candidate_v100.py",
    "tests/test_sustain103_release_v109_acceptance_rehearsal.py",
    "docs/recovery/sustain103_june27_successor_runtime_release_v109.md",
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
    release108 = json.loads((V108 / "release_manifest_v108.json").read_text(encoding="utf-8"))
    inventory108 = json.loads((V108 / "source_inventory_v108.json").read_text(encoding="utf-8"))
    with zipfile.ZipFile(PREDECESSOR_ZIP, "r") as old:
        bad = old.testzip()
        if bad:
            raise SystemExit(f"predecessor ZIP integrity failure: {bad}")
        snapshot = {}
        for relative, expected in release108["runtime_sources"].items():
            member = "snapshot/" + relative
            payload = old.read(member)
            if sha_bytes(payload) != expected:
                raise SystemExit(f"accepted v108 snapshot mismatch: {relative}")
            snapshot[relative] = payload
    if {row["path"]: row["sha256"] for row in inventory108["sources"]} != release108["runtime_sources"]:
        raise SystemExit("accepted v108 source inventory mismatch")

    runtime = dict(release108["runtime_sources"])
    for relative in ADDITIONAL_RUNTIME:
        path = ROOT / relative
        if path.is_symlink() or not path.is_file():
            raise SystemExit(f"candidate runtime source missing or linked: {relative}")
        payload = path.read_bytes()
        snapshot[relative] = payload
        runtime[relative] = sha_bytes(payload)
    sources = [{"path": key, "sha256": runtime[key]} for key in sorted(runtime)]
    inventory = {"format": "SUSTAIN103_SUCCESSOR_RUNTIME_SOURCE_INVENTORY_V109",
                 "source_count": len(sources), "sources": sources,
                 "predecessor_inventory_sha256": sha(V108 / "source_inventory_v108.json"),
                 "historical_source_map_sha256": release108["historical_source_map_sha256"]}
    inventory_path = OUT / "source_inventory_v109.json"

    release = {
        "format": "SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE_V109",
        "release_number": 109,
        "release_id": "sustain103-june27-successor-runtime-v109",
        "predecessor_release": {"release_id": release108["release_id"],
            "release_zip_sha256": sha(PREDECESSOR_ZIP),
            "release_manifest_sha256": sha(V108 / "release_manifest_v108.json")},
        "historical_source_map_sha256": release108["historical_source_map_sha256"],
        "runtime_sources": {key: runtime[key] for key in sorted(runtime)},
        "accepted_prefix": {"proof_sha256": sha(PREFIX_PROOF), "accepted_date_count": 443,
            "source_identity_count": 73, "through": "2023-06-26", "successor_owns_outputs": False},
        "scope": {"batch_id": "sustain103-june27-canary", "dates": ["2023-06-27"],
            "max_dates": 1, "exception_attempt_id": "7762ceaa377644fd9b4ecda9a03e4f00",
            "original_failed_attempt_id": "b6d0a70da88a4888903ee5d6734b9158",
            "stop_before": "2023-06-28"},
        "authority": {"production": False, "permit_issuance": False, "lease_activation": False,
            "worker_launch": False, "reconstruction": False, "publication": False,
            "continuation": False},
    }
    release_path = OUT / "release_manifest_v109.json"
    package_manifest_path = OUT / "package_manifest.json"
    zip_path = OUT / ZIP_NAME
    qualification_inventory_path = OUT / "qualification_source_inventory_v109.json"
    OUT.mkdir(parents=True)
    write_json(release_path, release)
    write_json(inventory_path, inventory)
    qualification_sources = []
    for relative in QUALIFICATION_FILES:
        path = ROOT / relative
        if path.is_symlink() or not path.is_file():
            raise SystemExit(f"qualification source missing or linked: {relative}")
        qualification_sources.append({"path": relative, "sha256": sha(path)})
    write_json(qualification_inventory_path, {"format": "SUSTAIN103_V109_QUALIFICATION_SOURCE_INVENTORY_V100",
        "source_count": len(qualification_sources), "sources": qualification_sources})

    payload: dict[str, bytes] = {}
    payload.update({"snapshot/" + key: value for key, value in snapshot.items()})
    payload[f"release/release_manifest_v109.json"] = release_path.read_bytes()
    payload[f"release/source_inventory_v109.json"] = inventory_path.read_bytes()
    payload["release/accepted_prefix_physical_proof_v100.json"] = PREFIX_PROOF.read_bytes()
    payload["release/RECOVERY.md"] = GUIDE.read_bytes()
    payload["qualification/qualification_source_inventory_v109.json"] = qualification_inventory_path.read_bytes()
    payload["predecessor/sustain103_june27_successor_runtime_release_v108.zip"] = PREDECESSOR_ZIP.read_bytes()
    for row in qualification_sources:
        relative = row["path"]
        if relative == GUIDE.relative_to(ROOT).as_posix():
            payload["qualification/RECOVERY.md"] = (ROOT / relative).read_bytes()
        elif relative.startswith("tests/") or relative.startswith("tools/"):
            payload["qualification/sources/" + relative] = (ROOT / relative).read_bytes()

    package_manifest = {"format": "SUSTAIN103_SUCCESSOR_RELEASE_PACKAGE_MANIFEST_V109",
        "release_manifest_sha256": sha(release_path),
        "payload_sha256": {key: sha_bytes(payload[key]) for key in sorted(payload)}}
    write_json(package_manifest_path, package_manifest)
    members = {**payload, "package_manifest.json": package_manifest_path.read_bytes()}
    with zipfile.ZipFile(zip_path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(members):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            info.create_system = 0
            archive.writestr(info, members[name], compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(zip_path, "r") as archive:
        bad = archive.testzip()
        if bad:
            raise SystemExit(f"candidate ZIP integrity failure: {bad}")
        if json.loads(archive.read("package_manifest.json")) != package_manifest:
            raise SystemExit("embedded package manifest mismatch")
        if {name for name in archive.namelist() if name.startswith("snapshot/")} != {
            "snapshot/" + key for key in runtime
        }:
            raise SystemExit("candidate runtime snapshot membership mismatch")
    result = {"decision": "SUSTAIN103_V109_CANDIDATE_PACKAGED",
        "release_zip": str(zip_path.relative_to(ROOT)).replace("\\", "/"),
        "release_zip_sha256": sha(zip_path), "release_manifest_sha256": sha(release_path),
        "package_manifest_sha256": sha(package_manifest_path), "source_inventory_sha256": sha(inventory_path),
        "runtime_source_count": len(runtime), "qualification_source_inventory_sha256": sha(qualification_inventory_path),
        "qualification_source_count": len(qualification_sources), "payload_count": len(payload),
        "accepted_prefix_proof_sha256": sha(PREFIX_PROOF), "predecessor_release_zip_sha256": sha(PREDECESSOR_ZIP),
        "production_authority_granted": False}
    write_json(OUT / "package_build_report_v109.json", result)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
