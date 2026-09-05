
from __future__ import annotations

import argparse
import ast
import collections
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.164"
ACCEPTED_DATE = "2026-08-27"
ACCEPTED_COMPACT = "20260827"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
WRAPPER_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.ps1"
)
ACCEPTED_OUTPUT_REL = Path(
    "artifacts/current_run/04_current_option_chain/"
    "signalforge_current_option_chain_20260827_v1120.jsonl"
)

V163_RUN_REL = Path(
    "artifacts/current_run/04_stage04a_date_parameterized_shadow_parity_v1163/"
    "stage04a_shadow_run_evidence_v1163.json"
)
V163_SUMMARY_REL = Path(
    "artifacts/current_run/04_stage04a_date_parameterized_shadow_parity_v1163/"
    "stage04a_date_parameterized_shadow_summary_v1163.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_stage04a_shadow_invocation_repair_v1164"
)
SHADOW_STAGE_TOKEN = (
    "04_stage04a_shadow_invocation_repair_v1164/"
    "shadow_runs/20260827"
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


def argparse_contract(source_text: str) -> list[dict[str, Any]]:
    tree = ast.parse(source_text)
    rows = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = None
        if isinstance(node.func, ast.Attribute):
            fn = node.func.attr
        elif isinstance(node.func, ast.Name):
            fn = node.func.id
        if fn != "add_argument":
            continue

        options = []
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                options.append(arg.value)

        kws = {}
        for kw in node.keywords:
            try:
                kws[kw.arg] = ast.unparse(kw.value)
            except Exception:
                kws[kw.arg] = None

        rows.append({
            "line_number": getattr(node, "lineno", None),
            "options": options,
            "keywords": kws,
            "required": kws.get("required") == "True",
        })
    return rows


def normalize_ps1(text: str) -> str:
    text = text.replace("`\r\n", " ").replace("`\n", " ")
    return text


def ps_variable_values(wrapper_text: str, repo: Path) -> dict[str, str]:
    vals = {
        "Repo": str(repo),
        "repo": str(repo),
    }

    # Capture simple quoted assignments only. Complex Resolve-Path expressions
    # are handled by known semantic variables such as Repo.
    for m in re.finditer(
        r'(?m)^\s*\$(\w+)\s*=\s*["\']([^"\']+)["\']\s*$',
        wrapper_text,
    ):
        vals[m.group(1)] = m.group(2)

    return vals


def tokenize_ps_call(call: str) -> list[str]:
    # PowerShell invocation lines here are simple enough to tokenize by quoted
    # strings or non-whitespace atoms after line continuation removal.
    return re.findall(r'"[^"]*"|\'[^\']*\'|\S+', call)


def recover_wrapper_invocation(
    wrapper_text: str,
    repo: Path,
) -> dict[str, Any]:
    text = normalize_ps1(wrapper_text)
    lines = text.splitlines()
    vars_map = ps_variable_values(text, repo)

    candidates = []
    for i, line in enumerate(lines, 1):
        low = line.lower()
        if "python" not in low:
            continue
        if "run_exact_current_option_chain_materialization_v1120.py" not in low and "$runner" not in low:
            continue
        candidates.append((i, line.strip()))

    if not candidates:
        return {
            "status": "not_recovered",
            "candidate_lines": [],
            "args": [],
        }

    # Prefer the invocation containing -- options.
    candidates.sort(key=lambda x: ("--" not in x[1], x[0]))
    line_no, line = candidates[0]
    toks = tokenize_ps_call(line)

    # Find the runner/python portion, then retain arguments after runner.
    runner_index = None
    for idx, tok in enumerate(toks):
        low = tok.lower().strip('"\'')
        if (
            low == "$runner"
            or low.endswith("run_exact_current_option_chain_materialization_v1120.py")
        ):
            runner_index = idx
            break

    if runner_index is None:
        return {
            "status": "runner_token_not_recovered",
            "candidate_lines": candidates,
            "selected_line": line,
            "args": [],
        }

    raw_args = toks[runner_index + 1:]
    args = []

    for tok in raw_args:
        clean = tok.strip()
        if clean in {";", "|"}:
            break
        if clean.startswith("#"):
            break

        if clean.startswith("$"):
            var = clean[1:].strip("{}")
            if var in vars_map:
                args.append(vars_map[var])
            elif var.lower() == "repo":
                args.append(str(repo))
            else:
                args.append(clean)
            continue

        if (clean.startswith('"') and clean.endswith('"')) or (
            clean.startswith("'") and clean.endswith("'")
        ):
            clean = clean[1:-1]

        args.append(clean)

    return {
        "status": "recovered",
        "candidate_lines": candidates,
        "selected_line_number": line_no,
        "selected_line": line,
        "raw_args": raw_args,
        "args": args,
    }


def fallback_args(
    contract: list[dict[str, Any]],
    repo: Path,
) -> list[str]:
    args = []

    for rec in contract:
        if not rec["required"]:
            continue
        opts = rec.get("options") or []
        long_opts = [x for x in opts if x.startswith("--")]
        if not long_opts:
            continue
        opt = long_opts[0]
        name = opt[2:].replace("-", "_").lower()

        if name in {"repo", "repository", "repository_root", "repo_root"}:
            args.extend([opt, str(repo)])
            continue

        # No guessing for other required values.
        return []

    return args


def patch_source(source_text: str) -> tuple[str, dict[str, Any]]:
    before = {
        "hyphen_date": source_text.count(ACCEPTED_DATE),
        "compact_date": source_text.count(ACCEPTED_COMPACT),
        "stage_dir": source_text.count("04_current_option_chain"),
    }

    if before["hyphen_date"] == 0 and before["compact_date"] == 0:
        raise RuntimeError("accepted producer no longer contains accepted date")
    if before["stage_dir"] == 0:
        raise RuntimeError("accepted producer no longer contains Stage 04a output token")

    patched = source_text.replace("04_current_option_chain", SHADOW_STAGE_TOKEN)

    after = {
        "hyphen_date": patched.count(ACCEPTED_DATE),
        "compact_date": patched.count(ACCEPTED_COMPACT),
        "original_stage_dir": patched.count("04_current_option_chain"),
        "shadow_stage_dir": patched.count(SHADOW_STAGE_TOKEN),
    }

    return patched, {"before": before, "after": after}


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
                raise RuntimeError(f"{path}:{line_no}: row is not object")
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "accepted": repo / ACCEPTED_OUTPUT_REL,
        "v163_run": repo / V163_RUN_REL,
        "v163_summary": repo / V163_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v163 = read_json(required["v163_summary"])
    if v163.get("decision") != "DATE_PARAMETERIZED_STAGE04A_SHADOW_PARITY_BLOCKED":
        raise RuntimeError("v1.0.163 did not establish blocked shadow parity")
    if v163.get("shadow_execution_returncode") != 2:
        raise RuntimeError("v1.0.163 failure was not return code 2")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    source_text = required["source"].read_text(encoding="utf-8", errors="strict")
    contract = argparse_contract(source_text)

    wrapper_path = repo / WRAPPER_REL
    wrapper_exists = wrapper_path.is_file()
    wrapper_text = (
        wrapper_path.read_text(encoding="utf-8-sig", errors="ignore")
        if wrapper_exists else ""
    )

    wrapper_invocation = (
        recover_wrapper_invocation(wrapper_text, repo)
        if wrapper_exists else {
            "status": "wrapper_missing",
            "args": [],
        }
    )

    invocation_args = wrapper_invocation.get("args") or []
    invocation_source = "accepted_ps1_wrapper"

    # Do not preserve unresolved PowerShell variables.
    unresolved = [x for x in invocation_args if str(x).startswith("$")]
    if unresolved:
        invocation_args = []

    if not invocation_args:
        invocation_args = fallback_args(contract, repo)
        invocation_source = "argparse_required_repo_fallback"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    v163_run = read_json(required["v163_run"])

    print("--- Stage 04a shadow invocation repair v1.0.164 ---")
    print(f"v1.0.163 return code:         {v163.get('shadow_execution_returncode')}")
    print("failure phase:                BEFORE parity")
    print(f"accepted wrapper exists:      {wrapper_exists}")
    print(f"invocation source:            {invocation_source}")
    print(f"recovered args:               {invocation_args}")
    print("date parameterization change: NONE")
    print("accepted source mutation:     NONE")
    print("accepted chain mutation:      NONE")
    print("historical date run:          NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- v1.0.163 stderr ---")
    print(v163_run.get("stderr") or "")
    print()

    print("--- accepted argparse contract ---")
    for rec in contract:
        print(
            f"line={rec['line_number']} options={rec['options']} "
            f"required={rec['required']} keywords={rec['keywords']}"
        )
    print()

    print("--- accepted wrapper invocation ---")
    print(json.dumps(wrapper_invocation, indent=2, sort_keys=True, default=str))
    print()

    blockers = []

    if not invocation_args and any(x["required"] for x in contract):
        blockers.append("accepted_invocation_arguments_not_recovered")

    source_sha_before = sha256_file(required["source"])
    accepted_sha_before = sha256_file(required["accepted"])

    patched_text, patch_evidence = patch_source(source_text)
    patched_path = out_dir / "accepted_stage04a_shadow_source_20260827_v1164.py.txt"
    patched_path.write_text(patched_text, encoding="utf-8")

    launcher = out_dir / "run_stage04a_shadow_20260827_v1164.py"
    write_launcher(
        launcher,
        required["source"],
        patched_path,
        invocation_args,
    )

    run_root = (
        out_dir / "shadow_runs" / ACCEPTED_COMPACT
    )

    proc = None
    outputs = []
    parity = None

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

        print("--- repaired shadow execution ---")
        print(f"return code:                  {proc.returncode}")
        print(f"output candidates:            {len(outputs)}")
        print("--- stdout tail ---")
        print(proc.stdout[-50000:])
        print("--- stderr tail ---")
        print(proc.stderr[-50000:])
        print()

        if proc.returncode != 0:
            blockers.append(f"repaired_shadow_execution_failed:{proc.returncode}")
        if len(outputs) != 1:
            blockers.append(
                f"expected_one_shadow_current_chain_jsonl_found_{len(outputs)}"
            )

    if not blockers and len(outputs) == 1:
        parity = compare_rows(required["accepted"], outputs[0])
        print("--- repaired row-level parity ---")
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
        decision = "STAGE04A_SHADOW_INVOCATION_REPAIRED_AND_PARITY_PROVEN"
        next_gate = "RUN_BOUNDED_HISTORICAL_SURFACE_ADAPTER_CANARY"
        ready = True
    else:
        decision = "STAGE04A_SHADOW_INVOCATION_REPAIR_INCOMPLETE"
        next_gate = "REPAIR_ONLY_REMAINING_EXACT_SHADOW_FAILURE"
        ready = False

    evidence = {
        "artifact_type": "signalforge_stage04a_shadow_invocation_repair_evidence",
        "runtime_version": VERSION,
        "v163_stderr": v163_run.get("stderr"),
        "argparse_contract": contract,
        "wrapper_exists": wrapper_exists,
        "wrapper_invocation": wrapper_invocation,
        "invocation_source": invocation_source,
        "invocation_args": invocation_args,
        "patch_evidence": patch_evidence,
        "launcher": str(launcher),
        "patched_source": str(patched_path),
        "returncode": proc.returncode if proc else None,
        "stdout": proc.stdout[-50000:] if proc else None,
        "stderr": proc.stderr[-50000:] if proc else None,
        "output_candidates": [str(p) for p in outputs],
        "parity": parity,
        "accepted_source_unchanged": source_unchanged,
        "accepted_chain_unchanged": accepted_unchanged,
    }

    evidence_path = out_dir / "stage04a_shadow_invocation_repair_evidence_v1164.json"
    evidence_path.write_text(
        json.dumps(evidence, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract_out = {
        "artifact_type": "signalforge_stage04a_shadow_invocation_repair_contract",
        "runtime_version": VERSION,
        "accepted_invocation_contract_reused": True,
        "date_parameterization_changed_from_v1163": False,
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

    contract_path = out_dir / "stage04a_shadow_invocation_repair_contract_v1164.json"
    contract_path.write_text(
        json.dumps(contract_out, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_stage04a_shadow_invocation_repair_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "invocation_source": invocation_source,
        "invocation_args": invocation_args,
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

    summary_path = out_dir / "stage04a_shadow_invocation_repair_summary_v1164.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"invocation_source:            {invocation_source}")
    print(f"invocation_args:              {invocation_args}")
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
