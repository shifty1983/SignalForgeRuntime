
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.181"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V180_EVIDENCE_REL = Path(
    "artifacts/current_run/04_historical_reconstructed_summary_bound_chain_canary_v1180/"
    "historical_reconstructed_summary_bound_chain_canary_evidence_v1180.json"
)
V180_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_reconstructed_summary_bound_chain_canary_v1180/"
    "historical_reconstructed_summary_bound_chain_canary_summary_v1180.json"
)
V179_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_req_summary_reconstruction_v1179/"
    "historical_req_summary_reconstruction_summary_v1179.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_v1180_failure_attribution_v1181"
)

TARGET_DATE = "2026-07-10"
DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def norm_path(v: str) -> str:
    return str(v).replace("\\", "/").lower()


def parse_traceback(stderr: str) -> dict[str, Any]:
    lines = stderr.splitlines()
    frames = []

    frame_re = re.compile(
        r'^\s*File\s+"(?P<file>[^"]+)",\s+line\s+(?P<line>\d+),\s+in\s+(?P<func>.+?)\s*$'
    )

    for i, line in enumerate(lines):
        m = frame_re.match(line)
        if not m:
            continue
        frames.append({
            "file": m.group("file"),
            "line": int(m.group("line")),
            "function": m.group("func").strip(),
            "source_line": lines[i + 1].strip() if i + 1 < len(lines) else None,
        })

    exc_type = None
    exc_message = None

    for line in reversed(lines):
        s = line.strip()
        if not s:
            continue
        m = re.match(
            r"^(?P<type>[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception)):\s*(?P<msg>.*)$",
            s,
        )
        if m:
            exc_type = m.group("type")
            exc_message = m.group("msg")
            break

    if exc_message is None:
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
    }


def select_stage04a_frame(tb: dict[str, Any], repo: Path, source_path: Path) -> dict[str, Any] | None:
    source_norm = norm_path(str(source_path))
    source_rel_norm = norm_path(str(SOURCE_REL))
    repo_norm = norm_path(str(repo))

    exact = []
    repo_frames = []

    for fr in tb["frames"]:
        f = norm_path(fr["file"])
        if (
            f == source_norm
            or f.endswith(source_rel_norm)
            or "_run_exact_current_option_chain_materialization_v1120_" in f
        ):
            exact.append(fr)
        if f.startswith(repo_norm):
            repo_frames.append(fr)

    if exact:
        return exact[-1]
    if repo_frames:
        return repo_frames[-1]
    if tb["frames"]:
        return tb["frames"][-1]
    return None


def source_context(path: Path, line_no: int, radius: int = 35) -> dict[str, Any]:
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

    matches.sort(key=lambda n: getattr(n, "end_lineno") - getattr(n, "lineno"))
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
        if start is None or end is None or not (start <= line_no <= end):
            continue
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
                ast.For,
                ast.With,
                ast.Try,
            ),
        ):
            candidates.append(node)

    if not candidates:
        return None

    candidates.sort(
        key=lambda n: (
            getattr(n, "end_lineno") - getattr(n, "lineno"),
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


def extract_string_literals_from_statement(statement_source: str | None) -> list[str]:
    if not statement_source:
        return []
    try:
        tree = ast.parse(statement_source)
    except Exception:
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.append(node.value)
    return out


def classify_failure(
    tb: dict[str, Any],
    stmt: dict[str, Any] | None,
    fn: dict[str, Any] | None,
    stderr: str,
    stdout: str,
) -> dict[str, Any]:
    msg = (tb.get("exception_message") or "").lower()
    stmt_src = (stmt or {}).get("source") or ""
    fn_src = (fn or {}).get("source") or ""

    blob = "\n".join([
        tb.get("exception_type") or "",
        tb.get("exception_message") or "",
        stmt_src,
        fn_src,
        stderr,
        stdout,
    ]).lower()

    categories = []
    evidence = []

    def add(name: str, terms: tuple[str, ...]):
        hits = [t for t in terms if t in blob]
        if hits:
            categories.append(name)
            evidence.append({"category": name, "hits": hits})

    add(
        "remaining_date_or_request_dependency",
        (
            "decision date mismatch",
            "2026-08-27",
            "20260827",
            "request",
            "summary",
        ),
    )
    add(
        "authority_date_or_partition_dependency",
        (
            "authority",
            "partition",
            "thetadata",
            "q3",
            "quote",
            "greek",
            "open_interest",
            "no files",
            "no rows",
        ),
    )
    add(
        "symbol_population_or_request_shape_dependency",
        (
            "615",
            "123",
            "965",
            "193",
            "symbol",
            "request count",
            "row count",
            "population",
        ),
    )
    add(
        "source_hash_or_provenance_dependency",
        (
            "sha256",
            "hash",
            "provenance",
            "source_search_requests",
            "contract",
        ),
    )
    add(
        "schema_merge_or_key_dependency",
        (
            "keyerror",
            "schema",
            "merge",
            "join",
            "duplicate",
            "column",
        ),
    )
    add(
        "worker_dependency",
        (
            "worker",
            "processpool",
            "executor",
            "multiprocessing",
            "pickle",
            "remote traceback",
        ),
    )
    add(
        "path_or_missing_artifact_dependency",
        (
            "filenotfound",
            "no such file",
            "not found",
            "missing",
            "does not exist",
            "path",
            "directory",
        ),
    )

    # Choose one repair gate based primarily on the exact exception message.
    if "decision date mismatch" in msg:
        repair = "TRACE_EXACT_REMAINING_DATE_OPERAND_AFTER_V1179_BINDING"
    elif "sha256" in msg or "hash" in msg or "provenance" in msg:
        repair = "RECONSTRUCT_ONLY_PROVEN_HISTORICAL_SOURCE_HASH_OR_PROVENANCE_FIELD"
    elif "no files" in msg or "no rows" in msg or "partition" in msg:
        repair = "TRACE_TARGET_DATE_TO_NORMALIZED_AUTHORITY_PARTITION"
    elif "symbol" in msg or "row count" in msg or "request count" in msg:
        repair = "RECONCILE_ONLY_PROVEN_HISTORICAL_REQUEST_POPULATION_ASSERTION"
    elif "keyerror" in msg or "schema" in msg or "merge" in msg or "join" in msg:
        repair = "REPAIR_ONLY_EXACT_HISTORICAL_SCHEMA_OR_JOIN_DIFFERENCE"
    elif "filenotfound" in msg or "not found" in msg or "missing" in msg:
        repair = "RECOVER_ONLY_EXACT_MISSING_HISTORICAL_ARTIFACT"
    elif "pickle" in msg or "multiprocessing" in msg:
        repair = "REPAIR_ONLY_EXACT_WORKER_RUNTIME_FAILURE"
    else:
        repair = "REPAIR_ONLY_EXACT_V1180_FAILING_STATEMENT"

    return {
        "categories": categories,
        "category_evidence": evidence,
        "recommended_repair": repair,
        "statement_string_literals": extract_string_literals_from_statement(stmt_src),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    required = {
        "source": repo / SOURCE_REL,
        "v180_evidence": repo / V180_EVIDENCE_REL,
        "v180_summary": repo / V180_SUMMARY_REL,
        "v179_summary": repo / V179_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    v179 = read_json(required["v179_summary"])
    if v179.get("decision") != "20260710_REQ_SUMMARY_RECONSTRUCTION_PROVEN":
        raise RuntimeError("v1.0.179 reconstruction is not proven")
    if v179.get("unresolved_required_fields"):
        raise RuntimeError("v1.0.179 still has unresolved required fields")

    v180 = read_json(required["v180_summary"])
    if v180.get("decision") != "HISTORICAL_SEARCH_REQUEST_BOUND_SURFACE_ADAPTER_CANARY_BLOCKED":
        raise RuntimeError("v1.0.180 did not establish blocked historical canary")
    if v180.get("shadow_returncode") != 1:
        raise RuntimeError(
            f"unexpected v1.0.180 shadow return code: {v180.get('shadow_returncode')}"
        )

    evidence180 = read_json(required["v180_evidence"])
    stderr = evidence180.get("stderr") or ""
    stdout = evidence180.get("stdout") or ""

    if not stderr.strip():
        raise RuntimeError("v1.0.180 evidence contains no saved stderr")

    tb = parse_traceback(stderr)
    frame = select_stage04a_frame(tb, repo, required["source"])

    stmt = None
    fn = None
    context = None
    mapped_source = None

    if frame is not None:
        frame_path = Path(frame["file"])
        f_norm = norm_path(str(frame_path))

        if (
            "_run_exact_current_option_chain_materialization_v1120_" in f_norm
            or f_norm.endswith(norm_path(str(SOURCE_REL)))
        ):
            mapped_source = required["source"]
        else:
            mapped_source = frame_path if frame_path.is_absolute() else repo / frame_path

        if mapped_source.is_file():
            stmt = failing_statement(mapped_source, frame["line"])
            fn = enclosing_function(mapped_source, frame["line"])
            context = source_context(mapped_source, frame["line"])

    classification = classify_failure(
        tb,
        stmt,
        fn,
        stderr,
        stdout,
    )

    blockers = []
    warnings = []

    if frame is None:
        blockers.append("v1180_traceback_frame_not_recovered")
    if stmt is None:
        blockers.append("v1180_exact_failing_statement_not_recovered")

    ready = not blockers

    if ready:
        decision = "EXACT_V1180_HISTORICAL_FAILURE_ATTRIBUTED"
        next_gate = classification["recommended_repair"]
    else:
        decision = "V1180_HISTORICAL_FAILURE_ATTRIBUTION_INCOMPLETE"
        next_gate = "USE_SAVED_V1180_STDERR_FOR_MANUAL_EXACT_REPAIR"

    print("--- historical v1.0.180 failure attribution v1.0.181 ---")
    print(f"target date:                  {TARGET_DATE}")
    print("v1.0.179 req_summary:         PROVEN")
    print("v1.0.180 shadow launch:       REACHED")
    print("new Stage 04a run:            NO")
    print("accepted source mutation:     NO")
    print("Forecast mutation:            NO")
    print("Opportunity mutation:         NO")
    print("Construction mutation:        NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- exact v1.0.180 stderr ---")
    print(stderr)
    print()

    print("--- v1.0.180 stdout tail ---")
    print(stdout[-30000:])
    print()

    print("--- parsed exception ---")
    print(f"exception_type:               {tb.get('exception_type')}")
    print(f"exception_message:            {tb.get('exception_message')}")
    print(f"traceback_frames:             {len(tb.get('frames') or [])}")
    print()

    print("--- traceback frames ---")
    for i, fr in enumerate(tb.get("frames") or [], 1):
        print(f"{i}. {fr['file']}:{fr['line']} in {fr['function']}")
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
        print("--- accepted producer source context ---")
        for rec in context["lines"]:
            marker = ">>" if rec["is_failure_line"] else "  "
            print(f"{marker} {rec['line']:5d}: {rec['text']}")
        print()

    print("--- failure classification ---")
    print(f"categories:                   {classification['categories']}")
    print(f"statement string literals:    {classification['statement_string_literals']}")
    print(f"recommended repair:           {classification['recommended_repair']}")
    print()

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    attribution = {
        "artifact_type": "signalforge_historical_v1180_failure_attribution",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "traceback": tb,
        "selected_frame": frame,
        "mapped_source": str(mapped_source) if mapped_source else None,
        "failing_statement": stmt,
        "enclosing_function": fn,
        "source_context": context,
        "classification": classification,
        "v180_stdout": stdout,
        "v180_stderr": stderr,
        "v180_patch_evidence": evidence180.get("patch_evidence"),
        "v180_reconstructed_req_summary": evidence180.get("reconstructed_req_summary"),
        "v180_reconstructed_req_summary_inspection": evidence180.get(
            "reconstructed_req_summary_inspection"
        ),
    }

    attribution_path = out_dir / "historical_v1180_failure_attribution_v1181.json"
    attribution_path.write_text(
        json.dumps(attribution, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_historical_v1180_failure_attribution_contract",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "new_stage04a_run_used": False,
        "v179_req_summary_reconstruction_considered_proven": True,
        "repair_scope": "exact_v1180_runtime_failure_only",
        "accepted_source_mutation_allowed": False,
        "forecast_mutated": False,
        "opportunity_mutated": False,
        "construction_mutated": False,
        "valuation_rerun": False,
        "candidate_retention_run": False,
        "strategy_family_eligibility_used": False,
        "workflow_current_mutated": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "historical_v1180_failure_attribution_contract_v1181.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_historical_v1180_failure_attribution_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "target_date": TARGET_DATE,
        "exception_type": tb.get("exception_type"),
        "exception_message": tb.get("exception_message"),
        "failure_file": frame.get("file") if frame else None,
        "failure_line": frame.get("line") if frame else None,
        "failure_function": frame.get("function") if frame else None,
        "failing_statement_type": stmt.get("node_type") if stmt else None,
        "failure_categories": classification["categories"],
        "statement_string_literals": classification["statement_string_literals"],
        "recommended_repair": classification["recommended_repair"],
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "attribution": str(attribution_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "historical_v1180_failure_attribution_summary_v1181.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"target_date:                  {TARGET_DATE}")
    print(f"exception_type:               {summary['exception_type']}")
    print(f"exception_message:            {summary['exception_message']}")
    print(f"failure_file:                 {summary['failure_file']}")
    print(f"failure_line:                 {summary['failure_line']}")
    print(f"failure_function:             {summary['failure_function']}")
    print(f"failing_statement_type:       {summary['failing_statement_type']}")
    print(f"failure_categories:           {summary['failure_categories']}")
    print(f"statement_string_literals:    {summary['statement_string_literals']}")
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
