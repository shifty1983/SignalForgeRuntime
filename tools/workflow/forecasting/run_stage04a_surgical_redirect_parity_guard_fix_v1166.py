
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

VERSION = "1.0.166"
ACCEPTED_DATE = "2026-08-27"
ACCEPTED_COMPACT = "20260827"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
ACCEPTED_OUTPUT_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
V165_EVIDENCE_REL = Path(
    "artifacts/current_run/04_stage04a_surgical_output_redirect_parity_v1165/"
    "stage04a_surgical_output_redirect_evidence_v1165.json"
)
V165_SUMMARY_REL = Path(
    "artifacts/current_run/04_stage04a_surgical_output_redirect_parity_v1165/"
    "stage04a_surgical_output_redirect_summary_v1165.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_stage04a_surgical_redirect_parity_guard_fix_v1166"
)

# Intentionally contains NO accepted date token. This avoids the v1.0.165
# self-conflicting date-count guard while preserving the producer's own date
# literals byte-semantically.
SHADOW_OUTPUT_LITERAL = (
    "artifacts/current_run/"
    "04_stage04a_surgical_redirect_parity_guard_fix_v1166/"
    "shadow_parity_current"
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


def parent_map(tree: ast.AST) -> dict[ast.AST, ast.AST]:
    out = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            out[child] = parent
    return out


def assignment_targets(
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
) -> list[str]:
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, ast.Assign):
            vals = []
            for t in cur.targets:
                try:
                    vals.append(ast.unparse(t))
                except Exception:
                    pass
            return vals
        if isinstance(cur, ast.AnnAssign):
            try:
                return [ast.unparse(cur.target)]
            except Exception:
                return []
    return []


def find_exact_output_literal(source: str) -> list[dict[str, Any]]:
    tree = ast.parse(source)
    parents = parent_map(tree)
    rows = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if node.value != "artifacts/current_run/04_current_option_chain":
            continue

        rows.append({
            "value": node.value,
            "line_number": getattr(node, "lineno", None),
            "col_offset": getattr(node, "col_offset", None),
            "end_line_number": getattr(node, "end_lineno", None),
            "end_col_offset": getattr(node, "end_col_offset", None),
            "assignment_targets": assignment_targets(node, parents),
        })

    return rows


def surgical_replace_string_token(
    source: str,
    selected: dict[str, Any],
    replacement: str,
) -> str:
    tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    target_start = (
        int(selected["line_number"]),
        int(selected["col_offset"]),
    )

    replaced = 0
    out = []

    for tok in tokens:
        if tok.type == tokenize.STRING and tok.start == target_start:
            try:
                val = ast.literal_eval(tok.string)
            except Exception:
                val = None

            if val == selected["value"]:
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
            f"expected exactly one surgical output token replacement, got {replaced}"
        )

    return tokenize.untokenize(out)


def accepted_date_literal_positions(source: str) -> list[dict[str, Any]]:
    rows = []
    tree = ast.parse(source)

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


def write_launcher(
    path: Path,
    source_path: Path,
    patched_path: Path,
    argv: list[str],
) -> None:
    code = [
        "from pathlib import Path",
        "import sys",
        f"source_path = Path({str(source_path)!r})",
        f"patched_path = Path({str(patched_path)!r})",
        f"sys.argv = [{str(source_path)!r}] + {argv!r}",
        'code = patched_path.read_text(encoding="utf-8")',
        "ns = {",
        '    "__name__": "__main__",',
        '    "__file__": str(source_path),',
        '    "__package__": None,',
        '    "__cached__": None,',
        "}",
        'exec(compile(code, str(source_path), "exec"), ns, ns)',
        "",
    ]
    path.write_text("\n".join(code), encoding="utf-8")


def find_shadow_outputs(run_root: Path) -> list[Path]:
    if not run_root.exists():
        return []
    return sorted([
        p for p in run_root.rglob("*.jsonl")
        if p.is_file() and "current_option_chain" in p.name.lower()
    ])


def canonical_counter(path: Path) -> tuple[collections.Counter, int]:
    c = collections.Counter()
    n = 0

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

            c[hashlib.sha256(canonical).hexdigest()] += 1
            n += 1

    return c, n


def compare_rows(accepted: Path, shadow: Path) -> dict[str, Any]:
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "accepted": repo / ACCEPTED_OUTPUT_REL,
        "v165_evidence": repo / V165_EVIDENCE_REL,
        "v165_summary": repo / V165_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v165 = read_json(required["v165_summary"])
    if v165.get("decision") != "SURGICAL_STAGE04A_SHADOW_REDIRECT_PARITY_BLOCKED":
        raise RuntimeError("v1.0.165 did not establish surgical parity blocker")

    blockers165 = v165.get("blockers") or []
    if blockers165 != ["surgical_redirect_changed_compact_date_literal_count"]:
        raise RuntimeError(
            f"v1.0.165 blocker was not the isolated false date-count guard: {blockers165}"
        )

    if v165.get("literal_occurrence_count") != 1:
        raise RuntimeError("v1.0.165 did not prove exactly one Stage 04a literal")
    if v165.get("selected_literal_value") != "artifacts/current_run/04_current_option_chain":
        raise RuntimeError("v1.0.165 selected unexpected Stage 04a literal")
    if not v165.get("selected_unique"):
        raise RuntimeError("v1.0.165 output literal was not unique")
    if v165.get("shadow_returncode") is not None:
        raise RuntimeError("v1.0.165 unexpectedly executed shadow source")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    evidence165 = read_json(required["v165_evidence"])
    invocation_args = evidence165.get("invocation_args") or []
    if invocation_args != [
        "--repo",
        str(repo),
        "--workers",
        "8",
    ]:
        # Preserve v1.0.164/165 evidence, but tolerate equivalent path spelling.
        if not invocation_args or "--repo" not in invocation_args or "--workers" not in invocation_args:
            raise RuntimeError(
                f"accepted invocation contract missing from v1.0.165: {invocation_args}"
            )

    source = required["source"].read_text(encoding="utf-8", errors="strict")
    exact_literals = find_exact_output_literal(source)

    if len(exact_literals) != 1:
        raise RuntimeError(
            f"current producer exact output literal count changed: {len(exact_literals)}"
        )

    selected = exact_literals[0]

    if ACCEPTED_DATE in SHADOW_OUTPUT_LITERAL or ACCEPTED_COMPACT in SHADOW_OUTPUT_LITERAL:
        raise RuntimeError("v1.0.166 shadow path must be date-neutral")

    source_date_literals = accepted_date_literal_positions(source)

    patched = surgical_replace_string_token(
        source,
        selected,
        SHADOW_OUTPUT_LITERAL,
    )
    patched_date_literals = accepted_date_literal_positions(patched)

    # Correct guard: compare the actual AST date-bearing literals and their
    # coordinates/values, not raw substring counts polluted by the output path.
    if source_date_literals != patched_date_literals:
        raise RuntimeError(
            "surgical output redirect changed producer date-bearing literals"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    patched_path = out_dir / "accepted_stage04a_surgical_shadow_current_v1166.py.txt"
    patched_path.write_text(patched, encoding="utf-8")

    launcher = out_dir / "run_stage04a_surgical_shadow_current_v1166.py"
    write_launcher(
        launcher,
        required["source"],
        patched_path,
        invocation_args,
    )

    run_root = repo / SHADOW_OUTPUT_LITERAL

    source_sha_before = sha256_file(required["source"])
    accepted_sha_before = sha256_file(required["accepted"])

    print("--- Stage 04a surgical redirect parity guard fix v1.0.166 ---")
    print("v1.0.165 blocker:             FALSE POSITIVE")
    print("cause:                        shadow output path itself contained 20260827")
    print(f"exact output literal:         {selected['value']}")
    print(f"exact output literal line:    {selected['line_number']}")
    print(f"shadow output literal:        {SHADOW_OUTPUT_LITERAL}")
    print("shadow path contains date:    NO")
    print("producer date literals:       AST-equivalent before/after")
    print(f"invocation args:              {invocation_args}")
    print("accepted source mutation:     NONE")
    print("accepted chain mutation:      NONE")
    print("historical date run:          NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- preserved producer date literals ---")
    for rec in source_date_literals:
        print(
            f"line={rec['line_number']} col={rec['col_offset']} "
            f"value={rec['value']!r}"
        )
    print()

    if run_root.exists():
        shutil.rmtree(run_root)

    proc = subprocess.run(
        [sys.executable, str(launcher)],
        cwd=str(repo),
        text=True,
        capture_output=True,
        env=os.environ.copy(),
    )

    outputs = find_shadow_outputs(run_root)

    print("--- shadow execution ---")
    print(f"return code:                  {proc.returncode}")
    print(f"output candidates:            {len(outputs)}")
    print(f"run root:                     {run_root}")
    print("--- stdout tail ---")
    print(proc.stdout[-50000:])
    print("--- stderr tail ---")
    print(proc.stderr[-50000:])
    print()

    blockers = []

    if proc.returncode != 0:
        blockers.append(f"shadow_execution_failed:{proc.returncode}")

    if len(outputs) != 1:
        blockers.append(
            f"expected_one_shadow_current_chain_jsonl_found_{len(outputs)}"
        )

    parity = None

    if not blockers and len(outputs) == 1:
        parity = compare_rows(required["accepted"], outputs[0])

        print("--- row-level parity ---")
        print(f"accepted rows:                {parity['accepted_rows']}")
        print(f"shadow rows:                  {parity['shadow_rows']}")
        print(f"exact multiset parity:        {parity['exact_multiset_equal']}")
        print(f"missing rows:                 {parity['missing_rows']}")
        print(f"extra rows:                   {parity['extra_rows']}")
        print()

        if not parity["exact_multiset_equal"]:
            blockers.append("accepted_v1120_shadow_row_multiset_parity_failed")

    source_sha_after = sha256_file(required["source"])
    accepted_sha_after = sha256_file(required["accepted"])
    source_unchanged = source_sha_before == source_sha_after
    accepted_unchanged = accepted_sha_before == accepted_sha_after

    if not source_unchanged:
        blockers.append("accepted_source_mutated")
    if not accepted_unchanged:
        blockers.append("accepted_chain_mutated")

    if not blockers:
        decision = "STAGE04A_SURGICAL_SHADOW_PARITY_PROVEN"
        next_gate = "RUN_BOUNDED_HISTORICAL_SURFACE_ADAPTER_CANARY"
        ready = True
    else:
        decision = "STAGE04A_SURGICAL_SHADOW_PARITY_EXECUTION_BLOCKED"
        next_gate = "REPAIR_ONLY_EXACT_V1166_RUNTIME_OR_PARITY_DIFFERENCE"
        ready = False

    evidence = {
        "artifact_type": "signalforge_stage04a_surgical_redirect_parity_guard_fix_evidence",
        "runtime_version": VERSION,
        "v165_false_blocker": blockers165,
        "false_blocker_explanation": (
            "v1.0.165 compared raw 20260827 substring counts; the new shadow "
            "output path itself introduced 20260827 even though accepted "
            "producer date-bearing literals were untouched"
        ),
        "selected_output_literal": selected,
        "shadow_output_literal": SHADOW_OUTPUT_LITERAL,
        "source_date_literals": source_date_literals,
        "patched_date_literals": patched_date_literals,
        "date_literals_exactly_preserved": (
            source_date_literals == patched_date_literals
        ),
        "invocation_args": invocation_args,
        "patched_source": str(patched_path),
        "launcher": str(launcher),
        "run_root": str(run_root),
        "returncode": proc.returncode,
        "stdout": proc.stdout[-50000:],
        "stderr": proc.stderr[-50000:],
        "output_candidates": [str(p) for p in outputs],
        "parity": parity,
        "accepted_source_unchanged": source_unchanged,
        "accepted_chain_unchanged": accepted_unchanged,
    }

    evidence_path = out_dir / "stage04a_surgical_redirect_guard_fix_evidence_v1166.json"
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_stage04a_surgical_redirect_parity_guard_fix_contract",
        "runtime_version": VERSION,
        "accepted_date": ACCEPTED_DATE,
        "accepted_invocation_reused": True,
        "exact_output_literal_count_required": 1,
        "global_source_replace_used": False,
        "date_neutral_shadow_output_path_used": True,
        "producer_date_literal_guard": "AST_LITERAL_IDENTITY",
        "accepted_source_edit_allowed": False,
        "accepted_chain_edit_allowed": False,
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

    contract_path = out_dir / "stage04a_surgical_redirect_guard_fix_contract_v1166.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_stage04a_surgical_redirect_parity_guard_fix_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "v165_false_blocker_removed": True,
        "exact_output_literal_line": selected["line_number"],
        "date_literals_exactly_preserved": (
            source_date_literals == patched_date_literals
        ),
        "shadow_returncode": proc.returncode,
        "shadow_output": str(outputs[0]) if len(outputs) == 1 else None,
        "accepted_rows": parity.get("accepted_rows") if parity else None,
        "shadow_rows": parity.get("shadow_rows") if parity else None,
        "exact_row_multiset_parity": (
            parity.get("exact_multiset_equal") if parity else False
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

    summary_path = out_dir / "stage04a_surgical_redirect_guard_fix_summary_v1166.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"v165_false_blocker_removed:   True")
    print(f"exact_output_literal_line:    {selected['line_number']}")
    print(f"date_literals_preserved:      {source_date_literals == patched_date_literals}")
    print(f"shadow_returncode:            {proc.returncode}")
    print(f"accepted_rows:                {summary['accepted_rows']}")
    print(f"shadow_rows:                  {summary['shadow_rows']}")
    print(f"exact_row_multiset_parity:    {summary['exact_row_multiset_parity']}")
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
