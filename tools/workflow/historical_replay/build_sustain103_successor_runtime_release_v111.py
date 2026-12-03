"""Build the isolated, hash-bound v111 successor runtime release candidate."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
OUT = Path(os.environ.get("SUSTAIN103_V111_BUILD_DIR",
    str(ROOT / "artifacts/srjpf/sustain103_june27_successor_runtime_release_v111_candidate"))).resolve()
V110_ZIP = ROOT / "artifacts/current_run/.isolated/sustain103-postv109-20261029/final/sustain103_june27_successor_runtime_release_v110.zip"
V110_MANIFEST = ROOT / "artifacts/current_run/.isolated/sustain103-postv109-20261029/final/release_manifest_v110.json"
V110_INVENTORY = ROOT / "artifacts/current_run/.isolated/sustain103-postv109-20261029/final/source_inventory_v110.json"
PREFIX_PROOF = ROOT / "artifacts/current_run/sustain103_june27_successor_runtime_release_v108_final/accepted_prefix_physical_proof_v100.json"
GUIDE = ROOT / "docs/recovery/sustain103_june27_successor_runtime_release_v111.md"
REGISTRY = ROOT / "workflow/governance/decision_registry_v100"
ADDITIONAL_RUNTIME = (
    "tools/workflow/governance/signalforge_admin_registry_successor_v107.py",
    "tools/workflow/historical_replay/sustain103_successor_runtime_release_resolver_v111.py",
    "tools/workflow/historical_replay/sustain103_june27_one_date_successor_v111.py",
    "tools/workflow/historical_replay/sustain103_june27_release_context_handoff_v111.py",
)
QUALIFICATION_FILES = (
    "tools/workflow/historical_replay/build_sustain103_successor_runtime_release_v111.py",
    "tests/test_sustain103_june27_release_context_handoff_v111.py",
    "tests/test_sustain103_registry_release_successor_v107.py",
    "docs/recovery/sustain103_june27_successor_runtime_release_v111.md",
)
VALIDATION_COMMANDS = (
    ("compile", "-B", "-m", "py_compile", *ADDITIONAL_RUNTIME, *QUALIFICATION_FILES[:-1]),
    ("tests", "-B", "-m", "unittest",
     "tests.test_sustain103_june27_release_context_handoff_v111",
     "tests.test_sustain103_registry_release_successor_v107", "-v"),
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
    from tools.workflow.governance import signalforge_admin_registry_successor_v107 as registry
    verified = registry.verify_registry(REGISTRY, repo=ROOT, source_root=ROOT)
    if (verified["event_count"] != 66 or verified["head_sha256"] != "fc8dd032a2502ca4dcb286e89eb82c4d1d096b03b765cc2c73f19f9647ba3963" or
            verified["pending_write_count"] != 0 or verified["next_release_number"] != 111):
        raise SystemExit("accepted registry predecessor mismatch")
    predecessor = json.loads(V110_MANIFEST.read_text(encoding="utf-8"))
    inventory_prev = json.loads(V110_INVENTORY.read_text(encoding="utf-8"))
    with zipfile.ZipFile(V110_ZIP, "r") as old:
        bad = old.testzip()
        if bad:
            raise SystemExit(f"accepted v110 ZIP integrity failure: {bad}")
        snapshot = {}
        for relative, expected in predecessor["runtime_sources"].items():
            member = "snapshot/" + relative
            payload = old.read(member)
            if sha_bytes(payload) != expected:
                raise SystemExit(f"accepted v110 snapshot mismatch: {relative}")
            current = ROOT / relative
            if current.is_symlink() or not current.is_file() or sha(current) != expected:
                raise SystemExit(f"accepted predecessor source changed; stop: {relative}")
            snapshot[relative] = payload
    if {row["path"]: row["sha256"] for row in inventory_prev["sources"]} != predecessor["runtime_sources"]:
        raise SystemExit("accepted v110 source inventory mismatch")
    runtime = dict(predecessor["runtime_sources"])
    for relative in ADDITIONAL_RUNTIME:
        path = ROOT / relative
        if path.is_symlink() or not path.is_file():
            raise SystemExit(f"v111 runtime source missing or linked: {relative}")
        payload = path.read_bytes(); snapshot[relative] = payload; runtime[relative] = sha_bytes(payload)
    prefix_sha = sha(PREFIX_PROOF)
    if prefix_sha != "0e9602fcdf4f0365b348465f7f402c1dda605f81f151aca93af9e1f158c0a04a":
        raise SystemExit("accepted prefix proof hash mismatch")
    inventory = {"format": "SUSTAIN103_SUCCESSOR_RUNTIME_SOURCE_INVENTORY_V111",
        "source_count": len(runtime), "sources": [{"path": k, "sha256": runtime[k]} for k in sorted(runtime)],
        "predecessor_inventory_sha256": sha(V110_INVENTORY),
        "historical_source_map_sha256": predecessor["historical_source_map_sha256"]}
    release = {"format": "SUSTAIN103_JUNE27_SUCCESSOR_RUNTIME_RELEASE_V111",
        "release_number": 111, "release_id": "sustain103-june27-successor-runtime-v111",
        "predecessor_release": {"release_id": predecessor["release_id"],
            "release_number": predecessor["release_number"], "release_zip_sha256": sha(V110_ZIP),
            "release_manifest_sha256": sha(V110_MANIFEST)},
        "historical_source_map_sha256": predecessor["historical_source_map_sha256"],
        "runtime_sources": {k: runtime[k] for k in sorted(runtime)},
        "accepted_prefix": {"proof_sha256": prefix_sha, "accepted_date_count": 443,
            "source_identity_count": 73, "through": "2023-06-26", "successor_owns_outputs": False},
        "scope": {"batch_id": "sustain103-june27-canary", "dates": ["2023-06-27"],
            "max_dates": 1, "exception_attempt_id": "7762ceaa377644fd9b4ecda9a03e4f00",
            "original_failed_attempt_id": "b6d0a70da88a4888903ee5d6734b9158", "stop_before": "2023-06-28"},
        "authority": {"production": False, "permit_issuance": False, "lease_activation": False,
            "worker_launch": False, "reconstruction": False, "publication": False, "continuation": False}}
    OUT.mkdir(parents=True)
    manifest_path=OUT/"release_manifest_v111.json"; inventory_path=OUT/"source_inventory_v111.json"
    write_json(manifest_path, release); write_json(inventory_path, inventory)
    qualification_sources=[]
    for relative in QUALIFICATION_FILES:
        path=ROOT/relative
        if path.is_symlink() or not path.is_file(): raise SystemExit(f"qualification source missing: {relative}")
        qualification_sources.append({"path":relative,"sha256":sha(path)})
    validation = []
    test_count = None
    test_output = ""
    for command in VALIDATION_COMMANDS:
        label, *args = command
        completed = subprocess.run([sys.executable, *args], cwd=ROOT, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900, check=False)
        output = completed.stdout
        validation.append({"name": label, "command": [sys.executable, *args],
            "returncode": completed.returncode, "output_sha256": sha_bytes(output.encode("utf-8"))})
        if label == "tests":
            test_output = output
            match = re.search(r"Ran\s+(\d+)\s+tests?\s+in\s+", output)
            test_count = int(match.group(1)) if match else None
        if completed.returncode != 0:
            raise SystemExit(f"v111 {label} validation failed; output follows:\n{output[-16000:]}")
    if test_count is None or test_count < 1 or "OK" not in test_output:
        raise SystemExit("v111 focused test result could not be independently parsed")
    # The source identities are frozen before validation; tests must not alter them.
    for row in qualification_sources:
        if sha(ROOT / row["path"]) != row["sha256"]:
            raise SystemExit(f"qualification source changed during validation: {row['path']}")
    for relative, expected in runtime.items():
        if sha(ROOT / relative) != expected:
            raise SystemExit(f"runtime source changed during validation: {relative}")
    write_json(OUT/"qualification_source_inventory_v111.json", {"format":"SUSTAIN103_V111_QUALIFICATION_SOURCE_INVENTORY_V100",
        "source_count":len(qualification_sources),"sources":qualification_sources})
    payload={"snapshot/"+k:v for k,v in snapshot.items()}
    payload[f"release/release_manifest_v111.json"]=manifest_path.read_bytes()
    payload[f"release/source_inventory_v111.json"]=inventory_path.read_bytes()
    payload["release/accepted_prefix_physical_proof_v100.json"]=PREFIX_PROOF.read_bytes()
    payload["release/RECOVERY.md"]=GUIDE.read_bytes()
    payload["predecessor/sustain103_june27_successor_runtime_release_v110.zip"]=V110_ZIP.read_bytes()
    qualification_inventory=OUT/"qualification_source_inventory_v111.json"
    payload["qualification/qualification_source_inventory_v111.json"]=qualification_inventory.read_bytes()
    for row in qualification_sources:
        rel=row["path"]
        payload["qualification/sources/"+rel]=(ROOT/rel).read_bytes()
    package={"format":"SUSTAIN103_SUCCESSOR_RELEASE_PACKAGE_MANIFEST_V111",
        "release_manifest_sha256":sha(manifest_path),"payload_sha256":{k:sha_bytes(payload[k]) for k in sorted(payload)}}
    package_path=OUT/"package_manifest.json"; write_json(package_path,package)
    zip_path=OUT/"sustain103_june27_successor_runtime_release_v111.zip"
    with zipfile.ZipFile(zip_path,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as zf:
        for name in sorted({**payload,"package_manifest.json":package_path.read_bytes()}):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0)); info.compress_type=zipfile.ZIP_DEFLATED
            info.external_attr=0o100644<<16; info.create_system=0
            zf.writestr(info,({**payload,"package_manifest.json":package_path.read_bytes()}[name]),compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
    with zipfile.ZipFile(zip_path) as zf:
        if zf.testzip(): raise SystemExit("v111 ZIP integrity failure")
        for rel, expected in runtime.items():
            if sha_bytes(zf.read("snapshot/"+rel))!=expected: raise SystemExit(f"snapshot mismatch: {rel}")
    validation_report = {"result":"PASS_ISOLATED_SUCCESSOR_RELEASE",
        "release_manifest_sha256":sha(manifest_path), "release_package_sha256":sha(zip_path),
        "passed":test_count, "expected_tests":test_count, "failed":0,
        "compile_status":"PASSED", "commands":validation,
        "test_output_sha256":sha_bytes(test_output.encode("utf-8")),
        "runtime_source_count":len(runtime), "qualification_source_count":len(qualification_sources),
        "registry_fixture_sequence_before":66, "registry_fixture_sequence_after":72,
        "production_authority_granted":False}
    report_path=OUT/"validation_report.json"; write_json(report_path,validation_report)
    result={"decision":"SUSTAIN103_V111_CANDIDATE_PACKAGED_NOT_ACCEPTED","release_zip":str(zip_path.relative_to(ROOT)).replace("\\","/"),
        "release_zip_sha256":sha(zip_path),"release_manifest_sha256":sha(manifest_path),
        "package_manifest_sha256":sha(package_path),"source_inventory_sha256":sha(inventory_path),
        "validation_report":str(report_path.relative_to(ROOT)).replace("\\","/"),
        "validation_report_sha256":sha(report_path), "focused_tests_passed":test_count,
        "runtime_source_count":len(runtime),"qualification_source_count":len(qualification_sources),
        "payload_count":len(payload),"accepted_prefix_proof_sha256":prefix_sha,
        "predecessor_release_zip_sha256":sha(V110_ZIP),"production_authority_granted":False}
    write_json(OUT/"package_build_report_v111.json",result); print(json.dumps(result,sort_keys=True)); return 0

if __name__=="__main__": raise SystemExit(main())
