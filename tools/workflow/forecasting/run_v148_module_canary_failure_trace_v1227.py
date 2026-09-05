
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.227"

V1226_EVIDENCE_REL = Path(
    "artifacts/current_run/04_v148_runtime_failure_reconciliation_v1226/"
    "v148_runtime_failure_reconciliation_evidence_v1226.json"
)
V1226_SUMMARY_REL = Path(
    "artifacts/current_run/04_v148_runtime_failure_reconciliation_v1226/"
    "v148_runtime_failure_reconciliation_summary_v1226.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_v148_module_canary_failure_trace_v1227"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

TRACE_RE = re.compile(
    r'File "([^"]+)", line (\d+), in ([^\r\n]+)'
)
MODULE_RE = re.compile(
    r"No module named ['\"]([^'\"]+)['\"]"
)
EXCEPTION_RE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception)):\s*(.*)$"
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def last_exception(stderr: str) -> dict[str, Any] | None:
    for line in reversed(stderr.splitlines()):
        m = EXCEPTION_RE.match(line)
        if m:
            return {
                "type": m.group(1),
                "message": m.group(2),
                "line": line.strip(),
            }
    return None


def classify(stderr: str) -> str:
    lower = stderr.lower()

    if "modulenotfounderror" in lower:
        return "module_not_found"
    if "importerror" in lower:
        return "import_error"
    if "filenotfounderror" in lower:
        return "file_not_found"
    if "keyerror" in lower:
        return "key_error"
    if "valueerror" in lower:
        return "value_error"
    if "typeerror" in lower:
        return "type_error"
    if "attributeerror" in lower:
        return "attribute_error"
    if "jsondecodeerror" in lower:
        return "json_decode_error"
    if "assertionerror" in lower:
        return "assertion_error"
    if "runtimeerror" in lower:
        return "runtime_error"
    return "unclassified"


def resolve_trace_path(repo: Path, raw: str) -> Path:
    p = Path(raw)
    if p.is_file():
        return p

    lower = raw.lower()
    marker = "signalforgeruntime"
    idx = lower.find(marker)
    if idx >= 0:
        suffix = raw[idx + len(marker):].lstrip("\\/")
        candidate = repo / Path(
            suffix.replace("\\", os.sep).replace("/", os.sep)
        )
        if candidate.is_file():
            return candidate

    return p


def source_contexts(repo: Path, stderr: str) -> list[dict[str, Any]]:
    out = []
    seen = set()

    for raw, line_text, function in TRACE_RE.findall(stderr):
        try:
            line_no = int(line_text)
        except Exception:
            continue

        path = resolve_trace_path(repo, raw)
        key = (str(path), line_no)
        if key in seen:
            continue
        seen.add(key)

        rec = {
            "trace_path": raw,
            "resolved_path": str(path),
            "exists": path.is_file(),
            "line": line_no,
            "function": function.strip(),
            "context": [],
        }

        if path.is_file():
            try:
                lines = path.read_text(
                    encoding="utf-8-sig",
                    errors="ignore",
                ).splitlines()
                start = max(1, line_no - 8)
                end = min(len(lines), line_no + 10)
                rec["context"] = [
                    {
                        "line": i,
                        "text": lines[i - 1][:3000],
                    }
                    for i in range(start, end + 1)
                ]
            except Exception as exc:
                rec["context_error"] = str(exc)

        out.append(rec)

    return out


def producer_imports(path: Path) -> list[dict[str, Any]]:
    imports = []

    if not path.is_file():
        return imports

    text = path.read_text(
        encoding="utf-8-sig",
        errors="ignore",
    )

    for i, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s.startswith("import ") or s.startswith("from "):
            imports.append({
                "line": i,
                "text": s[:2500],
            })

    return imports[:500]


def test_import(
    repo: Path,
    module_name: str,
) -> dict[str, Any]:
    env = dict(os.environ)

    src = str(repo / "src")
    root = str(repo)
    old = env.get("PYTHONPATH", "")

    pieces = [src, root]
    if old:
        pieces.append(old)
    env["PYTHONPATH"] = os.pathsep.join(pieces)

    code = (
        "import importlib, json\n"
        f"m=importlib.import_module({module_name!r})\n"
        "print(json.dumps({'module':m.__name__,'file':getattr(m,'__file__',None)}))\n"
    )

    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )

    return {
        "module": module_name,
        "returncode": proc.returncode,
        "stdout": proc.stdout[-10000:],
        "stderr": proc.stderr[-10000:],
        "pythonpath": env["PYTHONPATH"],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "evidence": repo / V1226_EVIDENCE_REL,
        "summary": repo / V1226_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing required {label}: {path}")

    wf = read_json(required["workflow"])
    if wf.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    s1226 = read_json(required["summary"])
    if (
        s1226.get("decision")
        != "V148_RUNTIME_FAILURE_CLASSIFIED_BUT_NOT_RECONCILED"
    ):
        raise RuntimeError(
            "v1.0.226 is not in expected module-canary blocked state"
        )

    ev1226 = read_json(required["evidence"])
    canary = ev1226.get("module_invocation_canary") or {}

    if not canary.get("attempted"):
        raise RuntimeError(
            "v1.0.226 module invocation canary was not attempted"
        )

    stderr = canary.get("stderr_tail") or ""
    stdout = canary.get("stdout_tail") or ""
    exc = last_exception(stderr)
    failure_class = classify(stderr)

    producer = Path(ev1226["producer"])

    print("--- v1.4.8 module canary failure trace v1.0.227 ---")
    print(f"producer:                     {producer}")
    print(f"module canary returncode:     {canary.get('returncode')}")
    print(f"classification:               {failure_class}")
    print(
        f"exception:                    "
        f"{exc['line'] if exc else None}"
    )
    print("replay attempted:             NO")
    print("source mutation:              NO")
    print("data discovery:               NO")
    print()

    print("--- captured module canary stderr ---")
    print(stderr if stderr else "<empty>")
    print()

    if stdout:
        print("--- captured module canary stdout ---")
        print(stdout)
        print()

    contexts = source_contexts(repo, stderr)

    print("--- traceback source context ---")
    for rec in contexts:
        print(
            f"{rec['resolved_path']} "
            f"line={rec['line']} "
            f"function={rec['function']} "
            f"exists={rec['exists']}"
        )
        for line in rec["context"]:
            marker = ">>" if line["line"] == rec["line"] else "  "
            print(
                f"{marker} {line['line']:5d}: {line['text']}"
            )
        print()

    missing_module = None
    m = MODULE_RE.search(stderr)
    if m:
        missing_module = m.group(1)

    import_test = None
    if missing_module:
        print("--- missing-module importability test ---")
        import_test = test_import(
            repo,
            missing_module,
        )
        print(f"module:                       {missing_module}")
        print(f"returncode:                   {import_test['returncode']}")
        if import_test["stdout"]:
            print(f"stdout:                       {import_test['stdout'].strip()}")
        if import_test["stderr"]:
            print("--- import stderr ---")
            print(import_test["stderr"])
        print()

    imports = producer_imports(producer)

    blockers = []
    warnings = []

    if exc is None:
        blockers.append(
            "module_canary_exception_not_parseable"
        )

    if failure_class == "module_not_found":
        if import_test and import_test["returncode"] == 0:
            decision = (
                "MODULE_CANARY_ENVIRONMENT_PATH_MISMATCH_PROVEN"
            )
            next_gate = (
                "RERUN_ONE_DATE_WITH_EXACT_IMPORT_TEST_PYTHONPATH_AND_MODULE_INVOCATION"
            )
            ready = True
        else:
            decision = (
                "MODULE_CANARY_MISSING_IMPORT_PROVEN"
            )
            next_gate = (
                "RECONCILE_ONLY_MISSING_MODULE_OR_PACKAGE_DEPENDENCY"
            )
            ready = False
            blockers.append(
                f"missing_module_not_importable:{missing_module}"
            )
    elif failure_class == "file_not_found":
        decision = (
            "MODULE_CANARY_MISSING_RUNTIME_FILE_PROVEN"
        )
        next_gate = (
            "RECONCILE_ONLY_FILE_PATH_REPORTED_BY_MODULE_CANARY"
        )
        ready = False
        blockers.append(
            "module_canary_file_not_found"
        )
    elif failure_class == "key_error":
        decision = (
            "MODULE_CANARY_SCHEMA_KEY_FAILURE_PROVEN"
        )
        next_gate = (
            "RECONCILE_ONLY_KEYERROR_SOURCE_AND_BOUND_INPUT_SCHEMA"
        )
        ready = False
        blockers.append(
            "module_canary_keyerror"
        )
    else:
        decision = (
            "MODULE_CANARY_RUNTIME_FAILURE_EXACTLY_TRACED"
        )
        next_gate = (
            "RECONCILE_ONLY_REPORTED_MODULE_CANARY_EXCEPTION"
        )
        ready = False
        blockers.append(
            f"module_canary_runtime_failure:{failure_class}"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence = {
        "artifact_type": (
            "signalforge_v148_module_canary_failure_trace_evidence"
        ),
        "runtime_version": VERSION,
        "producer": str(producer),
        "canary_returncode": canary.get("returncode"),
        "classification": failure_class,
        "exception": exc,
        "stderr_tail": stderr,
        "stdout_tail": stdout,
        "trace_contexts": contexts,
        "missing_module": missing_module,
        "missing_module_import_test": import_test,
        "producer_imports": imports,
        "replay_attempted": False,
        "source_mutation_used": False,
        "data_discovery_used": False,
    }
    evidence_path = (
        out_dir / "v148_module_canary_failure_trace_evidence_v1227.json"
    )
    write_json(evidence_path, evidence)

    summary = {
        "artifact_type": (
            "signalforge_v148_module_canary_failure_trace_summary"
        ),
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "classification": failure_class,
        "exception": exc,
        "missing_module": missing_module,
        "missing_module_import_test": import_test,
        "trace_context_count": len(contexts),
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
    }
    summary_path = (
        out_dir / "v148_module_canary_failure_trace_summary_v1227.json"
    )
    write_json(summary_path, summary)

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"classification:               {failure_class}")
    print(
        f"exception:                    "
        f"{exc['line'] if exc else None}"
    )
    print(f"missing_module:               {missing_module}")
    if import_test:
        print(
            f"missing_module_importable:    "
            f"{import_test['returncode'] == 0}"
        )
    print(f"trace_context_count:          {len(contexts)}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                    {next_gate}")
    print(f"evidence:                     {evidence_path}")
    print(f"summary:                      {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
