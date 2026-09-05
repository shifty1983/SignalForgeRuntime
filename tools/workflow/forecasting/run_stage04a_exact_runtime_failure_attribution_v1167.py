
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.167"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V166_EVIDENCE_REL = Path(
    "artifacts/current_run/04_stage04a_surgical_redirect_parity_guard_fix_v1166/"
    "stage04a_surgical_redirect_guard_fix_evidence_v1166.json"
)
V166_SUMMARY_REL = Path(
    "artifacts/current_run/04_stage04a_surgical_redirect_parity_guard_fix_v1166/"
    "stage04a_surgical_redirect_guard_fix_summary_v1166.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_stage04a_exact_runtime_failure_attribution_v1167"
)

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def parse_traceback(stderr: str) -> dict[str, Any]:
    lines = stderr.splitlines()

    frames = []
    exc_type = None
    exc_message = None

    frame_re = re.compile(
        r'^\s*File\s+"(?P<file>[^"]+)",\s+line\s+(?P<line>\d+),\s+in\s+(?P<func>.+?)\s*$'
    )

    for i, line in enumerate(lines):
        m = frame_re.match(line)
        if m:
            source_line = lines[i + 1].strip() if i + 1 < len(lines) else None
            frames.append({
                "file": m.group("file"),
                "line": int(m.group("line")),
                "function": m.group("func").strip(),
                "source_line": source_line,
            })

    # Last non-empty line matching "Type: message"
    for line in reversed(lines):
        s = line.strip()
        if not s:
            continue
        m = re.match(r"^(?P<type>[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception)):\s*(?P<msg>.*)$", s)
        if m:
            exc_type = m.group("type")
            exc_message = m.group("msg")
            break

    if exc_type is None:
        # SystemExit / explicit print / custom fatal text.
        for line in reversed(lines):
            s = line.strip()
            if s:
                exc_message = s
                break

    return {
        "frames": frames,
        "exception_type": exc_type,
        "exception_message": exc_message,
        "stderr_line_count": len(lines),
        "stderr": stderr,
    }


def normalize_path(v: str) -> str:
    return str(v).replace("\\", "/").lower()


def select_relevant_frame(
    traceback: dict[str, Any],
    repo: Path,
    source: Path,
) -> dict[str, Any] | None:
    source_norm = normalize_path(str(source))
    repo_norm = normalize_path(str(repo))

    exact = []
    repo_frames = []

    for frame in traceback["frames"]:
        f = normalize_path(frame["file"])
        if f == source_norm or f.endswith(normalize_path(str(SOURCE_REL))):
            exact.append(frame)
        if f.startswith(repo_norm):
            repo_frames.append(frame)

    if exact:
        return exact[-1]
    if repo_frames:
        return repo_frames[-1]
    if traceback["frames"]:
        return traceback["frames"][-1]
    return None


def source_context(path: Path, line_no: int, radius: int = 20) -> dict[str, Any]:
    lines = read_text(path).splitlines()
    start = max(1, line_no - radius)
    end = min(len(lines), line_no + radius)

    return {
        "path": str(path),
        "line": line_no,
        "start_line": start,
        "end_line": end,
        "lines": [
            {
                "line": i,
                "text": lines[i - 1],
                "is_failure_line": i == line_no,
            }
            for i in range(start, end + 1)
        ],
    }


def enclosing_function(path: Path, line_no: int) -> dict[str, Any] | None:
    text = read_text(path)
    tree = ast.parse(text, filename=str(path))
    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue

        start = getattr(node, "lineno", None)
        end = getattr(node, "end_lineno", None)
        if start is None or end is None:
            continue
        if start <= line_no <= end:
            matches.append(node)

    if not matches:
        return None

    # Most specific nested function.
    matches.sort(key=lambda n: (getattr(n, "end_lineno") - getattr(n, "lineno")))
    node = matches[0]

    try:
        src = ast.get_source_segment(text, node) or ast.unparse(node)
    except Exception:
        src = None

    return {
        "function": node.name,
        "line": node.lineno,
        "end_line": node.end_lineno,
        "source": src,
    }


def failing_statement(path: Path, line_no: int) -> dict[str, Any] | None:
    text = read_text(path)
    tree = ast.parse(text, filename=str(path))
    candidates = []

    for node in ast.walk(tree):
        start = getattr(node, "lineno", None)
        end = getattr(node, "end_lineno", None)
        if start is None or end is None:
            continue
        if start <= line_no <= end:
            if isinstance(
                node,
                (
                    ast.Raise,
                    ast.Assert,
                    ast.If,
                    ast.Assign,
                    ast.AnnAssign,
                    ast.Expr,
                    ast.Call,
                    ast.Return,
                    ast.With,
                    ast.For,
                    ast.Try,
                ),
            ):
                candidates.append(node)

    if not candidates:
        return None

    candidates.sort(
        key=lambda n: (
            (getattr(n, "end_lineno") - getattr(n, "lineno")),
            0 if isinstance(n, (ast.Raise, ast.Assert, ast.Call)) else 1,
        )
    )
    node = candidates[0]

    try:
        src = ast.get_source_segment(text, node) or ast.unparse(node)
    except Exception:
        src = None

    return {
        "node_type": type(node).__name__,
        "line": getattr(node, "lineno", None),
        "end_line": getattr(node, "end_lineno", None),
        "source": src,
    }


def classify_failure(
    tb: dict[str, Any],
    frame: dict[str, Any] | None,
    statement: dict[str, Any] | None,
    function: dict[str, Any] | None,
) -> dict[str, Any]:
    parts = [
        tb.get("exception_type") or "",
        tb.get("exception_message") or "",
        (frame or {}).get("source_line") or "",
        (statement or {}).get("source") or "",
        (function or {}).get("source") or "",
    ]
    blob = "\n".join(parts).lower()

    categories = []
    evidence = []

    rules = [
        (
            "output_path_contract",
            (
                "output",
                "artifact",
                "04_current_option_chain",
                "current_option_chain",
                "out_dir",
                "output_dir",
                "output root",
            ),
        ),
        (
            "provenance_or_exact_path_contract",
            (
                "provenance",
                "canonical",
                "exact path",
                "expected path",
                "expected output",
                "must equal",
                "resolved",
            ),
        ),
        (
            "source_authority_contract",
            (
                "authority",
                "thetadata",
                "normalized",
                "quote",
                "greek",
                "open_interest",
            ),
        ),
        (
            "missing_file_or_directory",
            (
                "filenotfound",
                "no such file",
                "cannot find",
                "does not exist",
                "missing",
            ),
        ),
        (
            "runtime_readiness_contract",
            (
                "runtimeerror",
                "not ready",
                "blocker",
                "failed",
                "mismatch",
                "expected",
            ),
        ),
        (
            "subprocess_or_worker_failure",
            (
                "worker",
                "subprocess",
                "processpool",
                "future",
                "exit code",
                "returncode",
            ),
        ),
    ]

    for name, terms in rules:
        hits = [term for term in terms if term in blob]
        if hits:
            categories.append(name)
            evidence.append({
                "category": name,
                "hits": hits,
            })

    # More specific recommended repair based on exact failure shape.
    if "output_path_contract" in categories and "provenance_or_exact_path_contract" in categories:
        repair = "PRESERVE_CANONICAL_OUTPUT_PATH_IN_PRODUCER_AND_INTERCEPT_FILE_WRITE_EXTERNALLY"
        rationale = (
            "The accepted producer appears to validate or semantically depend on the exact "
            "canonical Stage 04a output path. A source-level output-path replacement is therefore "
            "not behavior-preserving. The shadow should preserve the producer's canonical path "
            "string and redirect only the filesystem write operation."
        )
    elif "output_path_contract" in categories:
        repair = "TRACE_OUTPUT_DIRECTORY_USE_AND_REDIRECT_ONLY_FINAL_WRITE_CALL"
        rationale = (
            "The output path participates in runtime logic. Keep the exact path value through "
            "validation and redirect only the final file creation/write boundary."
        )
    elif "missing_file_or_directory" in categories:
        repair = "RECREATE_REQUIRED_SHADOW_PARENT_OR_PRESERVE_REQUIRED_CANONICAL_INPUT_PATH"
        rationale = (
            "The shadow execution is failing on a physical path dependency rather than option "
            "chain semantics. Repair only the missing path dependency."
        )
    elif "source_authority_contract" in categories:
        repair = "PRESERVE_ACCEPTED_AUTHORITY_BINDING_AND_TRACE_FAILING_SOURCE_SELECTION"
        rationale = (
            "The failure is at the accepted authority binding. Do not alter output or date logic "
            "until the exact authority selection failure is reconciled."
        )
    else:
        repair = "REPAIR_EXACT_FAILING_STATEMENT_ONLY"
        rationale = (
            "No stronger failure class is proven. Use the exact failing source statement and "
            "exception message as the sole repair scope."
        )

    return {
        "categories": categories,
        "category_evidence": evidence,
        "recommended_repair": repair,
        "rationale": rationale,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v166_evidence": repo / V166_EVIDENCE_REL,
        "v166_summary": repo / V166_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    v166 = read_json(required["v166_summary"])
    if v166.get("decision") != "STAGE04A_SURGICAL_SHADOW_PARITY_EXECUTION_BLOCKED":
        raise RuntimeError("v1.0.166 did not establish real runtime failure")
    if v166.get("shadow_returncode") != 1:
        raise RuntimeError("v1.0.166 runtime failure was not return code 1")

    evidence = read_json(required["v166_evidence"])
    stderr = evidence.get("stderr") or ""
    stdout = evidence.get("stdout") or ""

    if not stderr.strip():
        raise RuntimeError("v1.0.166 evidence contains no stderr to attribute")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    tb = parse_traceback(stderr)
    frame = select_relevant_frame(
        tb,
        repo,
        required["source"],
    )

    context = None
    fn = None
    stmt = None

    if frame is not None:
        frame_path = Path(frame["file"])
        if not frame_path.is_absolute():
            frame_path = repo / frame_path

        # The launcher intentionally compiled patched source using the accepted
        # producer filename, so map exact producer path back to accepted source.
        if normalize_path(str(frame_path)).endswith(normalize_path(str(SOURCE_REL))):
            frame_path = required["source"]

        if frame_path.is_file():
            context = source_context(frame_path, frame["line"])
            fn = enclosing_function(frame_path, frame["line"])
            stmt = failing_statement(frame_path, frame["line"])

    classification = classify_failure(tb, frame, stmt, fn)

    print("--- Stage 04a exact runtime failure attribution v1.0.167 ---")
    print("source execution:             NO")
    print("new shadow run:               NO")
    print("evidence source:              v1.0.166 saved stderr")
    print("repair scope:                 exact traceback frame only")
    print("Forecast mutation:            NO")
    print("Construction mutation:        NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- exact v1.0.166 stderr ---")
    print(stderr)
    print()

    print("--- parsed exception ---")
    print(f"exception_type:               {tb.get('exception_type')}")
    print(f"exception_message:            {tb.get('exception_message')}")
    print(f"traceback_frames:             {len(tb.get('frames') or [])}")
    print()

    print("--- traceback frames ---")
    for i, fr in enumerate(tb.get("frames") or [], 1):
        print(
            f"{i}. {fr['file']}:{fr['line']} in {fr['function']}"
        )
        print(f"   {fr.get('source_line')}")
    print()

    print("--- selected failing frame ---")
    print(json.dumps(frame, indent=2, sort_keys=True, default=str))
    print()

    if stmt:
        print("--- exact failing statement ---")
        print(f"type:                         {stmt['node_type']}")
        print(f"line:                         {stmt['line']}..{stmt['end_line']}")
        print(stmt["source"])
        print()

    if fn:
        print("--- enclosing function ---")
        print(f"function:                     {fn['function']}")
        print(f"lines:                        {fn['line']}..{fn['end_line']}")
        print()

    if context:
        print("--- accepted source context ---")
        for rec in context["lines"]:
            marker = ">>" if rec["is_failure_line"] else "  "
            print(f"{marker} {rec['line']:5d}: {rec['text']}")
        print()

    print("--- failure classification ---")
    print(f"categories:                   {classification['categories']}")
    print(f"recommended repair:           {classification['recommended_repair']}")
    print(f"rationale:                    {classification['rationale']}")
    print()

    blockers = []
    if frame is None:
        blockers.append("traceback_frame_not_recovered")
    if stmt is None:
        blockers.append("exact_failing_statement_not_recovered")

    ready = not blockers

    if ready:
        decision = "EXACT_STAGE04A_SHADOW_RUNTIME_FAILURE_ATTRIBUTED"
        next_gate = classification["recommended_repair"]
    else:
        decision = "STAGE04A_SHADOW_RUNTIME_FAILURE_ATTRIBUTION_INCOMPLETE"
        next_gate = "PRINT_FULL_V1166_STDERR_AND_SOURCE_CONTEXT_MANUALLY"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    attribution = {
        "artifact_type": "signalforge_stage04a_exact_runtime_failure_attribution",
        "runtime_version": VERSION,
        "traceback": tb,
        "selected_frame": frame,
        "failing_statement": stmt,
        "enclosing_function": fn,
        "source_context": context,
        "classification": classification,
        "v166_stdout_tail": stdout[-20000:],
        "v166_stderr": stderr,
    }

    attribution_path = out_dir / "stage04a_exact_runtime_failure_attribution_v1167.json"
    attribution_path.write_text(
        json.dumps(attribution, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_stage04a_exact_runtime_failure_attribution_contract",
        "runtime_version": VERSION,
        "source_execution_used": False,
        "new_shadow_run_used": False,
        "evidence_source": str(V166_EVIDENCE_REL).replace("\\", "/"),
        "repair_scope": "exact_v1166_traceback_failure_only",
        "forecast_mutated": False,
        "construction_mutated": False,
        "valuation_rerun": False,
        "historical_date_run": False,
        "strategy_family_eligibility_used": False,
        "workflow_current_mutated": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "stage04a_exact_runtime_failure_contract_v1167.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_stage04a_exact_runtime_failure_attribution_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "exception_type": tb.get("exception_type"),
        "exception_message": tb.get("exception_message"),
        "selected_failure_file": frame.get("file") if frame else None,
        "selected_failure_line": frame.get("line") if frame else None,
        "selected_failure_function": frame.get("function") if frame else None,
        "failing_statement_type": stmt.get("node_type") if stmt else None,
        "failure_categories": classification["categories"],
        "recommended_repair": classification["recommended_repair"],
        "warning_count": 0,
        "warnings": [],
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "attribution": str(attribution_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "stage04a_exact_runtime_failure_summary_v1167.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"exception_type:               {summary['exception_type']}")
    print(f"exception_message:            {summary['exception_message']}")
    print(f"failure_file:                 {summary['selected_failure_file']}")
    print(f"failure_line:                 {summary['selected_failure_line']}")
    print(f"failure_function:             {summary['selected_failure_function']}")
    print(f"failing_statement_type:       {summary['failing_statement_type']}")
    print(f"failure_categories:           {summary['failure_categories']}")
    print(f"recommended_repair:           {summary['recommended_repair']}")
    print(f"blocker_count:                {len(blockers)}")
    for b in blockers:
        print(f"  BLOCKER: {b}")
    print(f"next_gate:                     {next_gate}")
    print(f"attribution:                   {attribution_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
