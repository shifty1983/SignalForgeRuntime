
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.163"
ACCEPTED_DATE = "2026-08-27"
ACCEPTED_DATE_COMPACT = "20260827"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
ACCEPTED_OUTPUT_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
V162_SUMMARY_REL = Path(
    "artifacts/current_run/04_stage04a_internal_date_binding_trace_v1162/"
    "stage04a_internal_date_binding_summary_v1162.json"
)
V162_EVIDENCE_REL = Path(
    "artifacts/current_run/04_stage04a_internal_date_binding_trace_v1162/"
    "stage04a_date_binding_evidence_v1162.json"
)
WORKFLOW_STATUS_REL = Path("workflow/current/signalforge_current_stage_status.json")

OUT_DIR_REL = Path(
    "artifacts/current_run/04_stage04a_date_parameterized_shadow_parity_v1163"
)

SHADOW_STAGE_TOKEN = (
    "04_stage04a_date_parameterized_shadow_parity_v1163/"
    "shadow_runs/{date_compact}"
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


def source_date_evidence_ok(evidence: dict[str, Any]) -> bool:
    hardcoded = evidence.get("hardcoded_date_nodes") or []
    if not hardcoded:
        return False

    blob = json.dumps(hardcoded, default=str)
    return ACCEPTED_DATE in blob or ACCEPTED_DATE_COMPACT in blob


def patch_source(
    source_text: str,
    decision_date: str,
    shadow_stage_token: str,
) -> tuple[str, dict[str, Any]]:
    compact = decision_date.replace("-", "")

    counts_before = {
        "accepted_date_hyphen": source_text.count(ACCEPTED_DATE),
        "accepted_date_compact": source_text.count(ACCEPTED_DATE_COMPACT),
        "stage_dir_token": source_text.count("04_current_option_chain"),
    }

    if (
        counts_before["accepted_date_hyphen"] == 0
        and counts_before["accepted_date_compact"] == 0
    ):
        raise RuntimeError(
            "accepted producer source no longer contains the proven hardcoded date"
        )

    if counts_before["stage_dir_token"] == 0:
        raise RuntimeError(
            "accepted producer source does not contain exact Stage 04a output directory token"
        )

    patched = source_text.replace(ACCEPTED_DATE, decision_date)
    patched = patched.replace(ACCEPTED_DATE_COMPACT, compact)
    patched = patched.replace("04_current_option_chain", shadow_stage_token)

    counts_after = {
        "accepted_date_hyphen": patched.count(ACCEPTED_DATE),
        "accepted_date_compact": patched.count(ACCEPTED_DATE_COMPACT),
        "original_stage_dir_token": patched.count("04_current_option_chain"),
        "shadow_stage_token": patched.count(shadow_stage_token),
    }

    return patched, {
        "counts_before": counts_before,
        "counts_after": counts_after,
        "decision_date": decision_date,
        "decision_date_compact": compact,
        "shadow_stage_token": shadow_stage_token,
    }


def write_shadow_launcher(
    launcher: Path,
    source_path: Path,
    patched_source_path: Path,
) -> None:
    lines = [
        "from pathlib import Path",
        "import sys",
        "",
        f"source_path = Path({str(source_path)!r})",
        f"patched_path = Path({str(patched_source_path)!r})",
        'code = patched_path.read_text(encoding="utf-8")',
        "",
        "ns = {",
        '    "__name__": "__main__",',
        '    "__file__": str(source_path),',
        '    "__package__": None,',
        '    "__cached__": None,',
        "}",
        "",
        "try:",
        '    exec(compile(code, str(source_path), "exec"), ns, ns)',
        "except SystemExit as exc:",
        "    code_value = exc.code",
        "    if code_value is None:",
        "        raise SystemExit(0)",
        "    if isinstance(code_value, int):",
        "        raise",
        "    print(code_value, file=sys.stderr)",
        "    raise SystemExit(1)",
        "",
    ]
    launcher.write_text("\n".join(lines), encoding="utf-8")


def find_shadow_jsonl(run_root: Path) -> list[Path]:
    return sorted([
        p for p in run_root.rglob("*.jsonl")
        if p.is_file() and "current_option_chain" in p.name.lower()
    ])


def canonical_row_counter(path: Path) -> tuple[collections.Counter, dict[str, Any]]:
    counter = collections.Counter()
    field_sets = collections.Counter()
    row_count = 0
    date_fields = collections.Counter()
    sample_rows = []

    with path.open("r", encoding="utf-8-sig", errors="strict") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue

            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: expected JSON object")

            canonical = json.dumps(
                obj,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")

            counter[hashlib.sha256(canonical).hexdigest()] += 1
            field_sets[tuple(sorted(obj.keys()))] += 1
            row_count += 1

            if len(sample_rows) < 5:
                sample_rows.append(obj)

            for k, v in obj.items():
                klow = str(k).lower()
                if "date" in klow or "as_of" in klow:
                    date_fields[(str(k), str(v))] += 1

    return counter, {
        "row_count": row_count,
        "unique_canonical_row_hashes": len(counter),
        "field_set_counts": [
            {"fields": list(fields), "count": count}
            for fields, count in field_sets.most_common()
        ],
        "date_field_value_counts": [
            {"field": field, "value": value, "count": count}
            for (field, value), count in date_fields.most_common(100)
        ],
        "sample_rows": sample_rows,
    }


def compare_counters(
    accepted: collections.Counter,
    shadow: collections.Counter,
) -> dict[str, Any]:
    missing = accepted - shadow
    extra = shadow - accepted

    return {
        "exact_multiset_equal": not missing and not extra,
        "missing_canonical_rows": int(sum(missing.values())),
        "extra_canonical_rows": int(sum(extra.values())),
        "missing_hash_sample": list(missing.items())[:20],
        "extra_hash_sample": list(extra.items())[:20],
    }


def run_shadow(
    repo: Path,
    source_path: Path,
    out_dir: Path,
    decision_date: str,
) -> dict[str, Any]:
    compact = decision_date.replace("-", "")
    run_root = out_dir / "shadow_runs" / compact

    if run_root.exists():
        shutil.rmtree(run_root)

    stage_token = SHADOW_STAGE_TOKEN.format(date_compact=compact)

    source_text = source_path.read_text(encoding="utf-8", errors="strict")
    patched, patch_evidence = patch_source(
        source_text,
        decision_date,
        stage_token,
    )

    patched_path = out_dir / f"accepted_stage04a_shadow_source_{compact}_v1163.py.txt"
    patched_path.write_text(patched, encoding="utf-8")

    launcher = out_dir / f"run_accepted_stage04a_shadow_{compact}_v1163.py"
    write_shadow_launcher(launcher, source_path, patched_path)

    proc = subprocess.run(
        [sys.executable, str(launcher)],
        cwd=str(repo),
        text=True,
        capture_output=True,
        env=os.environ.copy(),
    )

    jsonls = find_shadow_jsonl(run_root)

    return {
        "decision_date": decision_date,
        "decision_date_compact": compact,
        "run_root": str(run_root),
        "patched_source": str(patched_path),
        "launcher": str(launcher),
        "patch_evidence": patch_evidence,
        "returncode": proc.returncode,
        "stdout": proc.stdout[-50000:],
        "stderr": proc.stderr[-50000:],
        "output_jsonl_candidates": [str(p) for p in jsonls],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "accepted_output": repo / ACCEPTED_OUTPUT_REL,
        "v162_summary": repo / V162_SUMMARY_REL,
        "v162_evidence": repo / V162_EVIDENCE_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v162 = read_json(required["v162_summary"])
    if v162.get("decision") != "STAGE04A_DATE_IS_HARDCODED_IN_ACCEPTED_PRODUCER_PATH":
        raise RuntimeError("v1.0.162 did not establish the hardcoded-date branch")

    evidence162 = read_json(required["v162_evidence"])
    if not source_date_evidence_ok(evidence162):
        raise RuntimeError(
            "v1.0.162 evidence does not contain the accepted hardcoded date"
        )

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j_structure_valuation")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    source_sha_before = sha256_file(required["source"])
    accepted_sha_before = sha256_file(required["accepted_output"])

    print("--- Stage 04a date-parameterized shadow parity v1.0.163 ---")
    print(f"accepted producer:            {required['source']}")
    print(f"accepted chain:               {required['accepted_output']}")
    print(f"parity date:                  {ACCEPTED_DATE}")
    print("accepted source mutation:     NONE")
    print("accepted chain mutation:      NONE")
    print("shadow output root:           dedicated v1.0.163 artifact directory")
    print("historical run authorized:    NOT YET")
    print("Forecast mutation:            NO")
    print("Construction mutation:        NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    run = run_shadow(
        repo,
        required["source"],
        out_dir,
        ACCEPTED_DATE,
    )

    run_path = out_dir / "stage04a_shadow_run_evidence_v1163.json"
    run_path.write_text(
        json.dumps(run, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- shadow execution ---")
    print(f"return code:                  {run['returncode']}")
    print(f"output candidates:            {len(run['output_jsonl_candidates'])}")
    print(f"run root:                     {run['run_root']}")
    print()
    print("--- shadow stdout tail ---")
    print(run["stdout"])
    print("--- shadow stderr tail ---")
    print(run["stderr"])
    print()

    blockers = []
    warnings = []

    if run["returncode"] != 0:
        blockers.append(f"shadow_execution_failed:{run['returncode']}")

    if len(run["output_jsonl_candidates"]) != 1:
        blockers.append(
            f"expected_one_shadow_current_chain_jsonl_found_{len(run['output_jsonl_candidates'])}"
        )

    parity = None
    accepted_stats = None
    shadow_stats = None
    shadow_output = None

    if not blockers:
        shadow_output = Path(run["output_jsonl_candidates"][0])

        print("--- row-level parity comparison ---")
        accepted_counter, accepted_stats = canonical_row_counter(required["accepted_output"])
        shadow_counter, shadow_stats = canonical_row_counter(shadow_output)
        parity = compare_counters(accepted_counter, shadow_counter)

        print(f"accepted rows:                {accepted_stats['row_count']}")
        print(f"shadow rows:                  {shadow_stats['row_count']}")
        print(f"exact row multiset parity:    {parity['exact_multiset_equal']}")
        print(f"missing rows:                 {parity['missing_canonical_rows']}")
        print(f"extra rows:                   {parity['extra_canonical_rows']}")
        print()

        if not parity["exact_multiset_equal"]:
            blockers.append("accepted_v1120_shadow_row_multiset_parity_failed")

    source_sha_after = sha256_file(required["source"])
    accepted_sha_after = sha256_file(required["accepted_output"])

    source_unchanged = source_sha_before == source_sha_after
    accepted_unchanged = accepted_sha_before == accepted_sha_after

    if not source_unchanged:
        blockers.append("accepted_source_mutated")
    if not accepted_unchanged:
        blockers.append("accepted_current_chain_mutated")

    if not blockers:
        decision = "DATE_PARAMETERIZED_STAGE04A_SHADOW_PARITY_PROVEN"
        next_gate = "RUN_BOUNDED_HISTORICAL_SURFACE_ADAPTER_CANARY"
        ready = True
    else:
        decision = "DATE_PARAMETERIZED_STAGE04A_SHADOW_PARITY_BLOCKED"
        next_gate = "REPAIR_SHADOW_PARAMETERIZATION_AGAINST_EXACT_PARITY_DIFFERENCE"
        ready = False

    parity_evidence = {
        "accepted_source": str(required["source"]),
        "accepted_source_sha256_before": source_sha_before,
        "accepted_source_sha256_after": source_sha_after,
        "accepted_source_unchanged": source_unchanged,
        "accepted_output": str(required["accepted_output"]),
        "accepted_output_sha256_before": accepted_sha_before,
        "accepted_output_sha256_after": accepted_sha_after,
        "accepted_output_unchanged": accepted_unchanged,
        "shadow_output": str(shadow_output) if shadow_output else None,
        "accepted_stats": accepted_stats,
        "shadow_stats": shadow_stats,
        "parity": parity,
        "run": run,
    }

    parity_path = out_dir / "stage04a_shadow_parity_evidence_v1163.json"
    parity_path.write_text(
        json.dumps(parity_evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_stage04a_date_parameterized_shadow_parity_contract",
        "runtime_version": VERSION,
        "accepted_date": ACCEPTED_DATE,
        "accepted_producer": str(SOURCE_REL).replace("\\", "/"),
        "accepted_output": str(ACCEPTED_OUTPUT_REL).replace("\\", "/"),
        "parameterization_contract": {
            "operate_on_artifact_shadow_copy_only": True,
            "accepted_source_edit_allowed": False,
            "accepted_output_edit_allowed": False,
            "date_replacement_authority": "v1.0.162 proven hardcoded-date evidence",
            "shadow_output_redirect_required": True,
            "historical_use_requires_accepted_date_row_level_parity": True,
        },
        "source_unchanged": source_unchanged,
        "accepted_output_unchanged": accepted_unchanged,
        "row_multiset_parity": (
            parity["exact_multiset_equal"] if parity else False
        ),
        "historical_adapter_use_authorized": ready,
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

    contract_path = out_dir / "stage04a_date_parameterized_shadow_contract_v1163.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_stage04a_date_parameterized_shadow_parity_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "accepted_date": ACCEPTED_DATE,
        "shadow_execution_returncode": run["returncode"],
        "shadow_output": str(shadow_output) if shadow_output else None,
        "accepted_row_count": (
            accepted_stats["row_count"] if accepted_stats else None
        ),
        "shadow_row_count": (
            shadow_stats["row_count"] if shadow_stats else None
        ),
        "exact_row_multiset_parity": (
            parity["exact_multiset_equal"] if parity else False
        ),
        "accepted_source_unchanged": source_unchanged,
        "accepted_output_unchanged": accepted_unchanged,
        "historical_adapter_use_authorized": ready,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "run_evidence": str(run_path),
        "parity_evidence": str(parity_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "stage04a_date_parameterized_shadow_summary_v1163.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"shadow_returncode:            {run['returncode']}")
    print(f"accepted_rows:                {summary['accepted_row_count']}")
    print(f"shadow_rows:                  {summary['shadow_row_count']}")
    print(f"exact_row_multiset_parity:    {summary['exact_row_multiset_parity']}")
    print(f"accepted_source_unchanged:    {source_unchanged}")
    print(f"accepted_chain_unchanged:     {accepted_unchanged}")
    print(f"historical_adapter_authorized:{ready}")
    print(f"warning_count:                {len(warnings)}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"run evidence:                 {run_path}")
    print(f"parity evidence:              {parity_path}")
    print(f"contract:                     {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
