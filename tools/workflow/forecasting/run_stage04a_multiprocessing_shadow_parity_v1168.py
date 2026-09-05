
from __future__ import annotations

import argparse
import ast
import collections
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tokenize
from pathlib import Path
from typing import Any

VERSION = "1.0.168"
ACCEPTED_DATE = "2026-08-27"
ACCEPTED_COMPACT = "20260827"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
ACCEPTED_OUTPUT_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)

V167_SUMMARY_REL = Path(
    "artifacts/current_run/04_stage04a_exact_runtime_failure_attribution_v1167/"
    "stage04a_exact_runtime_failure_summary_v1167.json"
)
V166_EVIDENCE_REL = Path(
    "artifacts/current_run/04_stage04a_surgical_redirect_parity_guard_fix_v1166/"
    "stage04a_surgical_redirect_guard_fix_evidence_v1166.json"
)

WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_stage04a_multiprocessing_shadow_parity_v1168"
)

SHADOW_OUTPUT_LITERAL = (
    "artifacts/current_run/"
    "04_stage04a_multiprocessing_shadow_parity_v1168/"
    "shadow_parity_current"
)

TEMP_SHADOW_NAME = (
    "_run_exact_current_option_chain_materialization_v1120_"
    "multiprocessing_shadow_v1168.py"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def exact_output_literal(source: str) -> dict[str, Any]:
    tree = ast.parse(source)
    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if node.value != "artifacts/current_run/04_current_option_chain":
            continue

        matches.append({
            "value": node.value,
            "line_number": getattr(node, "lineno", None),
            "col_offset": getattr(node, "col_offset", None),
        })

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one accepted Stage 04a output literal, found {len(matches)}"
        )

    return matches[0]


def date_bearing_literals(source: str) -> list[dict[str, Any]]:
    tree = ast.parse(source)
    rows = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if ACCEPTED_DATE not in node.value and ACCEPTED_COMPACT not in node.value:
            continue

        rows.append({
            "value": node.value,
            "line_number": getattr(node, "lineno", None),
            "col_offset": getattr(node, "col_offset", None),
        })

    return sorted(
        rows,
        key=lambda x: (
            x["line_number"] or 10**9,
            x["col_offset"] or 0,
            x["value"],
        ),
    )


def replace_exact_string_token(
    source: str,
    selected: dict[str, Any],
    replacement: str,
) -> str:
    toks = list(tokenize.generate_tokens(io.StringIO(source).readline))
    target = (int(selected["line_number"]), int(selected["col_offset"]))

    out = []
    replaced = 0

    for tok in toks:
        if tok.type == tokenize.STRING and tok.start == target:
            try:
                value = ast.literal_eval(tok.string)
            except Exception:
                value = None

            if value == selected["value"]:
                out.append(
                    tokenize.TokenInfo(
                        tok.type,
                        repr(replacement),
                        tok.start,
                        tok.end,
                        tok.line,
                    )
                )
                replaced += 1
                continue

        out.append(tok)

    if replaced != 1:
        raise RuntimeError(
            f"expected one surgical output token replacement; got {replaced}"
        )

    return tokenize.untokenize(out)


def canonical_counter(path: Path) -> tuple[collections.Counter, int]:
    counter = collections.Counter()
    count = 0

    with path.open("r", encoding="utf-8-sig", errors="strict") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue

            row = json.loads(line)
            if not isinstance(row, dict):
                raise RuntimeError(f"{path}:{line_no}: expected JSON object")

            canonical = json.dumps(
                row,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")

            counter[hashlib.sha256(canonical).hexdigest()] += 1
            count += 1

    return counter, count


def compare_jsonl_multiset(accepted: Path, shadow: Path) -> dict[str, Any]:
    a, an = canonical_counter(accepted)
    s, sn = canonical_counter(shadow)

    missing = a - s
    extra = s - a

    return {
        "accepted_rows": an,
        "shadow_rows": sn,
        "exact_multiset_equal": not missing and not extra,
        "missing_rows": int(sum(missing.values())),
        "extra_rows": int(sum(extra.values())),
        "missing_hash_sample": list(missing.items())[:20],
        "extra_hash_sample": list(extra.items())[:20],
    }


def find_shadow_jsonl(run_root: Path) -> list[Path]:
    if not run_root.exists():
        return []

    return sorted([
        p for p in run_root.rglob("*.jsonl")
        if p.is_file() and "current_option_chain" in p.name.lower()
    ])


def remove_temp_shadow(path: Path) -> dict[str, Any]:
    result = {
        "path": str(path),
        "existed_before_cleanup": path.exists(),
        "removed": False,
        "exists_after_cleanup": None,
    }

    try:
        if path.exists():
            path.unlink()
            result["removed"] = True
    finally:
        result["exists_after_cleanup"] = path.exists()

    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "accepted": repo / ACCEPTED_OUTPUT_REL,
        "v167_summary": repo / V167_SUMMARY_REL,
        "v166_evidence": repo / V166_EVIDENCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    v167 = read_json(required["v167_summary"])

    if v167.get("decision") != "EXACT_STAGE04A_SHADOW_RUNTIME_FAILURE_ATTRIBUTED":
        raise RuntimeError("v1.0.167 did not establish exact runtime attribution")

    if v167.get("exception_type") != "_pickle.PicklingError":
        raise RuntimeError(
            f"v1.0.167 exception is not PicklingError: {v167.get('exception_type')}"
        )

    exc_msg = v167.get("exception_message") or ""
    if "merge_symbol" not in exc_msg or "__main__.merge_symbol" not in exc_msg:
        raise RuntimeError(
            "v1.0.167 PicklingError is not the proven merge_symbol __main__ failure"
        )

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    evidence166 = read_json(required["v166_evidence"])
    invocation_args = evidence166.get("invocation_args") or []

    if "--repo" not in invocation_args or "--workers" not in invocation_args:
        raise RuntimeError(
            f"accepted CLI contract not present in v1.0.166 evidence: {invocation_args}"
        )

    source_path = required["source"]
    source = source_path.read_text(encoding="utf-8", errors="strict")

    selected = exact_output_literal(source)
    original_date_literals = date_bearing_literals(source)

    if ACCEPTED_DATE in SHADOW_OUTPUT_LITERAL or ACCEPTED_COMPACT in SHADOW_OUTPUT_LITERAL:
        raise RuntimeError("shadow parity path must be date-neutral")

    patched = replace_exact_string_token(
        source,
        selected,
        SHADOW_OUTPUT_LITERAL,
    )

    patched_date_literals = date_bearing_literals(patched)
    if original_date_literals != patched_date_literals:
        raise RuntimeError(
            "output redirect altered accepted producer date-bearing literals"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence_copy = out_dir / "accepted_stage04a_shadow_source_v1168.py.txt"
    evidence_copy.write_text(patched, encoding="utf-8")

    temp_shadow = source_path.parent / TEMP_SHADOW_NAME
    run_root = repo / SHADOW_OUTPUT_LITERAL

    if temp_shadow.exists():
        raise RuntimeError(
            f"temporary shadow script already exists; refusing overwrite: {temp_shadow}"
        )

    if run_root.exists():
        shutil.rmtree(run_root)

    source_sha_before = sha256_file(source_path)
    accepted_sha_before = sha256_file(required["accepted"])

    print("--- Stage 04a multiprocessing-safe shadow parity v1.0.168 ---")
    print("v1.0.167 exact exception:     _pickle.PicklingError")
    print("failed callable:              merge_symbol")
    print("root cause:                   exec-launched code not importable as __main__")
    print("output redirect:              same one-token surgical redirect as v1.0.166")
    print("producer date literals:       unchanged")
    print("accepted invocation:          reused")
    print(f"invocation args:              {invocation_args}")
    print("execution repair:             run patched source as a REAL .py script")
    print("temporary script location:    beside accepted producer")
    print("temporary script cleanup:     required")
    print("accepted source mutation:     NONE")
    print("accepted chain mutation:      NONE")
    print("historical date run:          NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    blockers = []
    proc = None
    outputs = []
    parity = None
    cleanup = None

    try:
        # A real script path is required on Windows so multiprocessing spawn can
        # reconstruct __main__ and pickle top-level merge_symbol correctly.
        temp_shadow.write_text(patched, encoding="utf-8")

        proc = subprocess.run(
            [sys.executable, str(temp_shadow), *invocation_args],
            cwd=str(repo),
            text=True,
            capture_output=True,
            env=os.environ.copy(),
        )

        outputs = find_shadow_jsonl(run_root)

        print("--- multiprocessing-safe shadow execution ---")
        print(f"return code:                  {proc.returncode}")
        print(f"output candidates:            {len(outputs)}")
        print(f"run root:                     {run_root}")
        print("--- stdout tail ---")
        print(proc.stdout[-50000:])
        print("--- stderr tail ---")
        print(proc.stderr[-50000:])
        print()

        if proc.returncode != 0:
            blockers.append(
                f"multiprocessing_safe_shadow_execution_failed:{proc.returncode}"
            )

        if len(outputs) != 1:
            blockers.append(
                f"expected_one_shadow_current_chain_jsonl_found_{len(outputs)}"
            )

        if not blockers and len(outputs) == 1:
            parity = compare_jsonl_multiset(
                required["accepted"],
                outputs[0],
            )

            print("--- exact row-level parity ---")
            print(f"accepted rows:                {parity['accepted_rows']}")
            print(f"shadow rows:                  {parity['shadow_rows']}")
            print(f"exact multiset parity:        {parity['exact_multiset_equal']}")
            print(f"missing rows:                 {parity['missing_rows']}")
            print(f"extra rows:                   {parity['extra_rows']}")
            print()

            if not parity["exact_multiset_equal"]:
                blockers.append(
                    "accepted_v1120_shadow_row_multiset_parity_failed"
                )

    finally:
        cleanup = remove_temp_shadow(temp_shadow)

    if cleanup["exists_after_cleanup"]:
        blockers.append("temporary_shadow_script_cleanup_failed")

    source_sha_after = sha256_file(source_path)
    accepted_sha_after = sha256_file(required["accepted"])

    source_unchanged = source_sha_before == source_sha_after
    accepted_unchanged = accepted_sha_before == accepted_sha_after

    if not source_unchanged:
        blockers.append("accepted_source_mutated")

    if not accepted_unchanged:
        blockers.append("accepted_chain_mutated")

    if not blockers:
        decision = "MULTIPROCESSING_SAFE_STAGE04A_SHADOW_PARITY_PROVEN"
        next_gate = "RUN_BOUNDED_HISTORICAL_SURFACE_ADAPTER_CANARY"
        ready = True
    else:
        decision = "MULTIPROCESSING_SAFE_STAGE04A_SHADOW_PARITY_BLOCKED"
        next_gate = "REPAIR_ONLY_EXACT_V1168_RUNTIME_OR_PARITY_DIFFERENCE"
        ready = False

    evidence = {
        "artifact_type": "signalforge_stage04a_multiprocessing_shadow_parity_evidence",
        "runtime_version": VERSION,
        "v167_exception_type": v167.get("exception_type"),
        "v167_exception_message": exc_msg,
        "execution_contract": {
            "exec_based_launcher_used": False,
            "real_python_script_used": True,
            "temporary_script_path": str(temp_shadow),
            "temporary_script_beside_accepted_producer": True,
            "reason": (
                "Windows multiprocessing spawn/pickling requires top-level "
                "merge_symbol to be discoverable through a real __main__ script"
            ),
        },
        "selected_output_literal": selected,
        "shadow_output_literal": SHADOW_OUTPUT_LITERAL,
        "accepted_date_literals": original_date_literals,
        "patched_date_literals": patched_date_literals,
        "date_literals_preserved": original_date_literals == patched_date_literals,
        "invocation_args": invocation_args,
        "artifact_shadow_source_copy": str(evidence_copy),
        "returncode": proc.returncode if proc else None,
        "stdout": proc.stdout[-50000:] if proc else None,
        "stderr": proc.stderr[-50000:] if proc else None,
        "output_candidates": [str(p) for p in outputs],
        "parity": parity,
        "cleanup": cleanup,
        "accepted_source_unchanged": source_unchanged,
        "accepted_chain_unchanged": accepted_unchanged,
    }

    evidence_path = out_dir / "stage04a_multiprocessing_shadow_parity_evidence_v1168.json"
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_stage04a_multiprocessing_shadow_parity_contract",
        "runtime_version": VERSION,
        "accepted_date": ACCEPTED_DATE,
        "root_cause_repair": "REAL_SCRIPT_EXECUTION_FOR_WINDOWS_MULTIPROCESSING_PICKLING",
        "accepted_invocation_reused": True,
        "global_source_replace_used": False,
        "surgical_output_literal_redirect_used": True,
        "producer_date_literals_modified": False,
        "accepted_source_edit_allowed": False,
        "accepted_chain_edit_allowed": False,
        "temporary_shadow_script_allowed": True,
        "temporary_shadow_script_must_be_removed": True,
        "historical_date_run": False,
        "row_level_parity_required": True,
        "historical_adapter_authorized": ready,
        "forecast_mutated": False,
        "construction_mutated": False,
        "valuation_rerun": False,
        "candidate_retention_run": False,
        "execution_adjustment_applied": False,
        "historical_expectancy_live_filter_applied": False,
        "strategy_family_eligibility_used": False,
        "workflow_current_mutated": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "stage04a_multiprocessing_shadow_parity_contract_v1168.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_stage04a_multiprocessing_shadow_parity_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "pickling_error_repaired_by_real_script_execution": True,
        "shadow_returncode": proc.returncode if proc else None,
        "shadow_output": str(outputs[0]) if len(outputs) == 1 else None,
        "accepted_rows": parity.get("accepted_rows") if parity else None,
        "shadow_rows": parity.get("shadow_rows") if parity else None,
        "exact_row_multiset_parity": (
            parity.get("exact_multiset_equal") if parity else False
        ),
        "date_literals_preserved": (
            original_date_literals == patched_date_literals
        ),
        "temporary_shadow_script_removed": (
            cleanup is not None and not cleanup["exists_after_cleanup"]
        ),
        "accepted_source_unchanged": source_unchanged,
        "accepted_chain_unchanged": accepted_unchanged,
        "historical_adapter_authorized": ready,
        "warning_count": 0,
        "warnings": [],
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "stage04a_multiprocessing_shadow_parity_summary_v1168.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print("pickling_repair:              real_script_execution")
    print(f"shadow_returncode:            {summary['shadow_returncode']}")
    print(f"accepted_rows:                {summary['accepted_rows']}")
    print(f"shadow_rows:                  {summary['shadow_rows']}")
    print(f"exact_row_multiset_parity:    {summary['exact_row_multiset_parity']}")
    print(f"date_literals_preserved:      {summary['date_literals_preserved']}")
    print(f"temp_shadow_removed:          {summary['temporary_shadow_script_removed']}")
    print(f"accepted_source_unchanged:    {source_unchanged}")
    print(f"accepted_chain_unchanged:     {accepted_unchanged}")
    print(f"historical_adapter_authorized:{ready}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"evidence:                      {evidence_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
