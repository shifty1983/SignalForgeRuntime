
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

VERSION = "1.0.165"
ACCEPTED_DATE = "2026-08-27"
ACCEPTED_COMPACT = "20260827"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
ACCEPTED_OUTPUT_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)
V164_EVIDENCE_REL = Path(
    "artifacts/current_run/04_stage04a_shadow_invocation_repair_v1164/"
    "stage04a_shadow_invocation_repair_evidence_v1164.json"
)
V164_SUMMARY_REL = Path(
    "artifacts/current_run/04_stage04a_shadow_invocation_repair_v1164/"
    "stage04a_shadow_invocation_repair_summary_v1164.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_stage04a_surgical_output_redirect_parity_v1165"
)
SHADOW_STAGE_COMPONENT = (
    "04_stage04a_surgical_output_redirect_parity_v1165/"
    "shadow_runs/20260827"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

OUTPUT_TARGET_WORDS = (
    "out", "output", "artifact", "dest", "destination",
    "result", "run_dir", "output_dir", "out_dir",
)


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


def nearest_ancestor(
    node: ast.AST,
    parents: dict[ast.AST, ast.AST],
    types: tuple[type, ...],
) -> ast.AST | None:
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, types):
            return cur
    return None


def assignment_targets(node: ast.AST | None) -> list[str]:
    if node is None:
        return []
    raw = []
    if isinstance(node, ast.Assign):
        raw = node.targets
    elif isinstance(node, ast.AnnAssign):
        raw = [node.target]
    elif isinstance(node, ast.NamedExpr):
        raw = [node.target]
    else:
        return []

    vals = []
    for t in raw:
        try:
            vals.append(ast.unparse(t))
        except Exception:
            pass
    return vals


def literal_occurrences(source: str) -> list[dict[str, Any]]:
    tree = ast.parse(source)
    parents = parent_map(tree)
    rows = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
            continue
        if "04_current_option_chain" not in node.value:
            continue

        assign = nearest_ancestor(
            node,
            parents,
            (ast.Assign, ast.AnnAssign, ast.NamedExpr),
        )
        call = nearest_ancestor(node, parents, (ast.Call,))

        targets = assignment_targets(assign)

        call_src = None
        if call is not None:
            try:
                call_src = ast.unparse(call)
            except Exception:
                call_src = None

        assign_src = None
        if assign is not None:
            try:
                assign_src = ast.unparse(assign)
            except Exception:
                assign_src = None

        score = 0
        reasons = []

        target_blob = " ".join(targets).lower()
        if any(word in target_blob for word in OUTPUT_TARGET_WORDS):
            score += 150
            reasons.append("output_like_assignment_target")

        if assign_src:
            low = assign_src.lower()
            if "artifacts" in low or "current_run" in low:
                score += 80
                reasons.append("artifact_path_assignment")
            if any(tok in low for tok in (".mkdir", "write_text", "open(", "jsonl")):
                score += 30
                reasons.append("write_or_output_context")

        if call_src:
            low = call_src.lower()
            if any(tok in low for tok in ("mkdir", "write", "open", "to_csv", "jsonl")):
                score += 40
                reasons.append("write_call_context")

        # Exact standalone stage component is safer than a larger message string.
        if node.value == "04_current_option_chain":
            score += 120
            reasons.append("exact_stage_component_literal")
        elif node.value.endswith("/04_current_option_chain") or node.value.endswith("\\04_current_option_chain"):
            score += 80
            reasons.append("path_suffix_stage_component")
        else:
            score -= 40
            reasons.append("embedded_stage_text_less_safe")

        rows.append({
            "value": node.value,
            "line_number": getattr(node, "lineno", None),
            "col_offset": getattr(node, "col_offset", None),
            "end_line_number": getattr(node, "end_lineno", None),
            "end_col_offset": getattr(node, "end_col_offset", None),
            "assignment_targets": targets,
            "assignment_source": assign_src,
            "call_source": call_src,
            "score": score,
            "reasons": reasons,
        })

    rows.sort(
        key=lambda r: (
            -r["score"],
            r["line_number"] or 10**9,
            r["col_offset"] or 0,
        )
    )
    return rows


def choose_redirect_literal(
    occurrences: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, bool]:
    if not occurrences:
        return None, False

    top = occurrences[0]
    if top["score"] < 100:
        return None, False

    if len(occurrences) == 1:
        return top, True

    second = occurrences[1]
    unique = top["score"] > second["score"]
    return top, unique


def surgical_replace_string_token(
    source: str,
    selected: dict[str, Any],
    replacement: str,
) -> str:
    """
    Replace only the STRING token that starts at the AST literal's exact
    line/column. This preserves every other byte of the accepted producer.
    """
    sio = io.StringIO(source)
    tokens = list(tokenize.generate_tokens(sio.readline))

    target_start = (
        int(selected["line_number"]),
        int(selected["col_offset"]),
    )

    replaced = 0
    out = []

    for tok in tokens:
        if (
            tok.type == tokenize.STRING
            and tok.start == target_start
        ):
            try:
                val = ast.literal_eval(tok.string)
            except Exception:
                val = None

            if val == selected["value"]:
                out.append(
                    tokenize.TokenInfo(
                        type=tok.type,
                        string=repr(replacement),
                        start=tok.start,
                        end=tok.end,
                        line=tok.line,
                    )
                )
                replaced += 1
                continue

        out.append(tok)

    if replaced != 1:
        raise RuntimeError(
            f"surgical string replacement expected 1 token, replaced {replaced}"
        )

    return tokenize.untokenize(out)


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
            blob = json.dumps(
                obj,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            ).encode("utf-8")
            c[hashlib.sha256(blob).hexdigest()] += 1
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


def classify_v164_stderr(stderr: str) -> dict[str, Any]:
    low = (stderr or "").lower()
    rules = [
        ("file_not_found", ("filenotfounderror", "no such file or directory", "cannot find the path")),
        ("runtime_contract", ("runtimeerror", "assertionerror", "valueerror")),
        ("permission", ("permissionerror", "access is denied")),
        ("import", ("modulenotfounderror", "importerror")),
        ("argparse", ("usage:", "unrecognized arguments", "the following arguments are required")),
    ]
    hits = [
        name for name, terms in rules
        if any(term in low for term in terms)
    ]
    return {
        "categories": hits,
        "stderr_tail": (stderr or "")[-20000:],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "accepted": repo / ACCEPTED_OUTPUT_REL,
        "v164_evidence": repo / V164_EVIDENCE_REL,
        "v164_summary": repo / V164_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v164 = read_json(required["v164_summary"])
    if v164.get("decision") != "STAGE04A_SHADOW_INVOCATION_REPAIR_INCOMPLETE":
        raise RuntimeError("v1.0.164 did not establish remaining shadow failure")
    if v164.get("shadow_returncode") != 1:
        raise RuntimeError("v1.0.164 remaining failure is not return code 1")

    invocation_args = v164.get("invocation_args") or []
    if not invocation_args:
        raise RuntimeError("v1.0.164 did not recover accepted invocation arguments")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v164_evidence = read_json(required["v164_evidence"])
    v164_failure = classify_v164_stderr(v164_evidence.get("stderr") or "")

    source = required["source"].read_text(encoding="utf-8", errors="strict")
    occurrences = literal_occurrences(source)
    selected, unique = choose_redirect_literal(occurrences)

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    print("--- Stage 04a surgical output redirect parity v1.0.165 ---")
    print("accepted invocation:          REUSED from v1.0.164")
    print(f"invocation args:              {invocation_args}")
    print("accepted date:                2026-08-27")
    print("date replacement:             NONE")
    print("global stage-dir replacement: REMOVED")
    print("redirect method:              one exact AST-located output string token")
    print("accepted source mutation:     NONE")
    print("accepted chain mutation:      NONE")
    print("historical date run:          NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- v1.0.164 failure attribution ---")
    print(f"categories:                   {v164_failure['categories']}")
    print(v164_failure["stderr_tail"])
    print()

    print("--- Stage 04a literal occurrences ---")
    for rec in occurrences:
        print(
            f"line={rec['line_number']} col={rec['col_offset']} "
            f"score={rec['score']} value={rec['value']!r}"
        )
        print(f"  targets: {rec['assignment_targets']}")
        print(f"  reasons: {rec['reasons']}")
        print(f"  assignment: {rec['assignment_source']}")
        print(f"  call: {rec['call_source']}")
    print()

    blockers = []

    if selected is None:
        blockers.append("no_safe_stage04a_output_literal_candidate")
    elif not unique:
        blockers.append("stage04a_output_literal_candidate_not_unique")

    source_sha_before = sha256_file(required["source"])
    accepted_sha_before = sha256_file(required["accepted"])

    patched_path = None
    launcher = None
    proc = None
    outputs = []
    parity = None

    if not blockers:
        print("--- selected surgical redirect ---")
        print(f"line:                         {selected['line_number']}")
        print(f"original literal:             {selected['value']!r}")
        print(f"replacement:                  {SHADOW_STAGE_COMPONENT!r}")
        print(f"assignment targets:           {selected['assignment_targets']}")
        print()

        patched = surgical_replace_string_token(
            source,
            selected,
            SHADOW_STAGE_COMPONENT,
        )

        # Verify the accepted date literals are byte-semantically untouched.
        if patched.count(ACCEPTED_DATE) != source.count(ACCEPTED_DATE):
            blockers.append("surgical_redirect_changed_hyphenated_date_literal_count")
        if patched.count(ACCEPTED_COMPACT) != source.count(ACCEPTED_COMPACT):
            blockers.append("surgical_redirect_changed_compact_date_literal_count")

        patched_path = out_dir / "accepted_stage04a_surgical_shadow_20260827_v1165.py.txt"
        patched_path.write_text(patched, encoding="utf-8")

        launcher = out_dir / "run_stage04a_surgical_shadow_20260827_v1165.py"
        write_launcher(
            launcher,
            required["source"],
            patched_path,
            invocation_args,
        )

    run_root = out_dir / "shadow_runs" / ACCEPTED_COMPACT

    if not blockers:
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

        print("--- surgical shadow execution ---")
        print(f"return code:                  {proc.returncode}")
        print(f"output candidates:            {len(outputs)}")
        print("--- stdout tail ---")
        print(proc.stdout[-50000:])
        print("--- stderr tail ---")
        print(proc.stderr[-50000:])
        print()

        if proc.returncode != 0:
            blockers.append(f"surgical_shadow_execution_failed:{proc.returncode}")
        if len(outputs) != 1:
            blockers.append(
                f"expected_one_shadow_current_chain_jsonl_found_{len(outputs)}"
            )

    if not blockers and len(outputs) == 1:
        parity = compare_rows(required["accepted"], outputs[0])

        print("--- surgical row-level parity ---")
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
        decision = "SURGICAL_STAGE04A_SHADOW_REDIRECT_PARITY_PROVEN"
        next_gate = "RUN_BOUNDED_HISTORICAL_SURFACE_ADAPTER_CANARY"
        ready = True
    else:
        decision = "SURGICAL_STAGE04A_SHADOW_REDIRECT_PARITY_BLOCKED"
        next_gate = "USE_EXACT_V1165_STDERR_OR_LITERAL_EVIDENCE_FOR_FINAL_REPAIR"
        ready = False

    evidence = {
        "artifact_type": "signalforge_stage04a_surgical_output_redirect_parity_evidence",
        "runtime_version": VERSION,
        "v164_failure": v164_failure,
        "invocation_args": invocation_args,
        "literal_occurrences": occurrences,
        "selected_literal": selected,
        "selected_unique": unique,
        "patched_source": str(patched_path) if patched_path else None,
        "launcher": str(launcher) if launcher else None,
        "returncode": proc.returncode if proc else None,
        "stdout": proc.stdout[-50000:] if proc else None,
        "stderr": proc.stderr[-50000:] if proc else None,
        "output_candidates": [str(p) for p in outputs],
        "parity": parity,
        "accepted_source_unchanged": source_unchanged,
        "accepted_chain_unchanged": accepted_unchanged,
    }

    evidence_path = out_dir / "stage04a_surgical_output_redirect_evidence_v1165.json"
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_stage04a_surgical_output_redirect_parity_contract",
        "runtime_version": VERSION,
        "accepted_invocation_reused": True,
        "accepted_date": ACCEPTED_DATE,
        "date_literal_modified": False,
        "global_stage_dir_replacement_used": False,
        "surgical_ast_located_literal_replacement_used": True,
        "accepted_source_edit_allowed": False,
        "accepted_chain_edit_allowed": False,
        "historical_date_run": False,
        "row_level_parity_required": True,
        "historical_adapter_authorized": ready,
        "strategy_family_eligibility_used": False,
        "workflow_current_mutated": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "stage04a_surgical_output_redirect_contract_v1165.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_stage04a_surgical_output_redirect_parity_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "v164_failure_categories": v164_failure["categories"],
        "literal_occurrence_count": len(occurrences),
        "selected_literal_line": selected["line_number"] if selected else None,
        "selected_literal_value": selected["value"] if selected else None,
        "selected_unique": unique,
        "shadow_returncode": proc.returncode if proc else None,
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

    summary_path = out_dir / "stage04a_surgical_output_redirect_summary_v1165.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"v164_failure_categories:      {summary['v164_failure_categories']}")
    print(f"literal_occurrence_count:     {len(occurrences)}")
    print(f"selected_literal_line:        {summary['selected_literal_line']}")
    print(f"selected_literal_value:       {summary['selected_literal_value']}")
    print(f"selected_unique:              {unique}")
    print(f"shadow_returncode:            {summary['shadow_returncode']}")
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
