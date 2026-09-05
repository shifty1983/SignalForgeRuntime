
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.175"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V174_EVIDENCE_REL = Path(
    "artifacts/current_run/04_historical_search_request_bound_chain_canary_v1174/"
    "historical_search_request_bound_chain_canary_evidence_v1174.json"
)
V174_SUMMARY_REL = Path(
    "artifacts/current_run/04_historical_search_request_bound_chain_canary_v1174/"
    "historical_search_request_bound_chain_canary_summary_v1174.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_stage04a_runtime_dependency_attribution_v1175"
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
        "stderr": stderr,
        "stderr_line_count": len(lines),
    }


def select_frame(
    traceback: dict[str, Any],
    repo: Path,
    source_path: Path,
) -> dict[str, Any] | None:
    source_norm = norm_path(str(source_path))
    source_rel_norm = norm_path(str(SOURCE_REL))
    repo_norm = norm_path(str(repo))

    exact = []
    repo_frames = []

    for frame in traceback["frames"]:
        f = norm_path(frame["file"])

        if (
            f == source_norm
            or f.endswith(source_rel_norm)
            or "_run_exact_current_option_chain_materialization_v1120_" in f
        ):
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


def source_context(path: Path, line_no: int, radius: int = 30) -> dict[str, Any]:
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

    matches.sort(
        key=lambda n: getattr(n, "end_lineno") - getattr(n, "lineno")
    )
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
        if not (start <= line_no <= end):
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


def classify_failure(
    tb: dict[str, Any],
    stmt: dict[str, Any] | None,
    fn: dict[str, Any] | None,
    stderr: str,
    stdout: str,
) -> dict[str, Any]:
    blob = "\n".join([
        tb.get("exception_type") or "",
        tb.get("exception_message") or "",
        (stmt or {}).get("source") or "",
        (fn or {}).get("source") or "",
        stderr or "",
        stdout or "",
    ]).lower()

    categories = []
    evidence = []

    rules = [
        (
            "remaining_current_date_dependency",
            (
                "2026-08-27",
                "20260827",
                "current date",
                "decision date mismatch",
                "date mismatch",
            ),
        ),
        (
            "search_request_shape_or_population_dependency",
            (
                "615",
                "123",
                "965",
                "193",
                "request rows",
                "request symbols",
                "search request",
                "request count",
                "symbol count",
            ),
        ),
        (
            "search_envelope_dependency",
            (
                "envelope",
                "adaptive_search",
                "search envelope",
                "expiry envelope",
                "strike zone",
            ),
        ),
        (
            "registry_or_topology_dependency",
            (
                "registry",
                "topology",
                "family",
                "strategy",
                "validator",
            ),
        ),
        (
            "authority_or_partition_dependency",
            (
                "authority",
                "normalized",
                "thetadata",
                "partition",
                "q3",
                "quote",
                "greek",
                "open_interest",
                "no files",
                "not found",
            ),
        ),
        (
            "schema_or_join_dependency",
            (
                "schema",
                "column",
                "keyerror",
                "merge",
                "join",
                "duplicate",
            ),
        ),
        (
            "worker_or_multiprocessing_failure",
            (
                "worker",
                "processpool",
                "future",
                "executor",
                "multiprocessing",
                "pickle",
            ),
        ),
        (
            "path_or_artifact_dependency",
            (
                "artifact",
                "path",
                "file",
                "directory",
                "missing",
                "does not exist",
                "filenotfound",
            ),
        ),
    ]

    for name, terms in rules:
        hits = [t for t in terms if t in blob]
        if hits:
            categories.append(name)
            evidence.append({
                "category": name,
                "hits": hits,
            })

    msg = (tb.get("exception_message") or "").lower()

    if "mismatch" in msg and "date" in msg:
        repair = "PARAMETERIZE_ONLY_THE_NEXT_PROVEN_DATE_BOUND_ARTIFACT"
        rationale = (
            "The historical request binding is now correct, but another accepted "
            "Stage 04a dependency still carries current-date semantics. Recover and "
            "bind only the artifact named by the failing statement."
        )
    elif "envelope" in msg or "search envelope" in blob:
        repair = "RECOVER_OR_REBUILD_20260710_ADAPTIVE_SEARCH_ENVELOPE"
        rationale = (
            "Stage 04a is now reaching a downstream search-envelope dependency. "
            "Use a genuine July 10 envelope if present; otherwise reproduce it from "
            "the accepted request/chain contract."
        )
    elif "registry" in msg or "topology" in msg:
        repair = "BIND_HISTORICAL_REQUEST_TO_ACCEPTED_REGISTRY_TOPOLOGY_CONTRACT"
        rationale = (
            "The failure is at the registry/topology dependency. Preserve current "
            "registry semantics and reconcile only the historical request binding."
        )
    elif "not found" in msg or "missing" in msg or "filenotfound" in blob:
        repair = "RECOVER_EXACT_MISSING_HISTORICAL_ARTIFACT_OR_AUTHORITY_PATH"
        rationale = (
            "The historical run is now blocked by one physical dependency. Recover "
            "that exact artifact/path rather than changing Stage 04a semantics."
        )
    elif "615" in blob or "123" in blob:
        repair = "RECONCILE_20260710_REQUEST_POPULATION_TO_STAGE04A_EXPECTATIONS"
        rationale = (
            "The genuine July 10 request is materially smaller than the current "
            "request. Determine whether Stage 04a expects full 965/193 population or "
            "accepts the historical 615/123 population before modifying anything."
        )
    else:
        repair = "REPAIR_ONLY_EXACT_V1174_FAILING_STATEMENT"
        rationale = (
            "No broader historical dependency class is proven. The exact failing "
            "statement and exception message should be the sole repair scope."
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
        "v174_evidence": repo / V174_EVIDENCE_REL,
        "v174_summary": repo / V174_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    v174 = read_json(required["v174_summary"])

    if v174.get("decision") != "HISTORICAL_SEARCH_REQUEST_BOUND_SURFACE_ADAPTER_CANARY_BLOCKED":
        raise RuntimeError("v1.0.174 did not establish blocked historical canary")

    if v174.get("shadow_returncode") != 1:
        raise RuntimeError(
            f"v1.0.174 shadow return code is not 1: {v174.get('shadow_returncode')}"
        )

    if v174.get("historical_request_rows") != 615:
        raise RuntimeError(
            f"unexpected July 10 request row count: {v174.get('historical_request_rows')}"
        )

    if v174.get("historical_request_symbols") != 123:
        raise RuntimeError(
            f"unexpected July 10 request symbol count: {v174.get('historical_request_symbols')}"
        )

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    evidence174 = read_json(required["v174_evidence"])
    stderr = evidence174.get("stderr") or ""
    stdout = evidence174.get("stdout") or ""

    if not stderr.strip():
        raise RuntimeError("v1.0.174 saved evidence contains no stderr")

    tb = parse_traceback(stderr)
    frame = select_frame(
        tb,
        repo,
        required["source"],
    )

    stmt = None
    fn = None
    context = None

    if frame is not None:
        frame_path = Path(frame["file"])

        if (
            "_run_exact_current_option_chain_materialization_v1120_" in frame_path.name
            or norm_path(str(frame_path)).endswith(norm_path(str(SOURCE_REL)))
        ):
            frame_path = required["source"]
        elif not frame_path.is_absolute():
            frame_path = repo / frame_path

        if frame_path.is_file():
            stmt = failing_statement(
                frame_path,
                frame["line"],
            )
            fn = enclosing_function(
                frame_path,
                frame["line"],
            )
            context = source_context(
                frame_path,
                frame["line"],
            )

    classification = classify_failure(
        tb,
        stmt,
        fn,
        stderr,
        stdout,
    )

    print("--- historical Stage 04a runtime dependency attribution v1.0.175 ---")
    print(f"target date:                  {TARGET_DATE}")
    print("v1.0.174 patcher status:      PASSED")
    print("historical request bound:     YES")
    print("historical request rows:      615")
    print("historical request symbols:   123")
    print("new historical run:           NO")
    print("source execution:             NO")
    print("Forecast mutation:            NO")
    print("Opportunity mutation:         NO")
    print("Construction mutation:        NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- exact v1.0.174 stderr ---")
    print(stderr)
    print()

    print("--- exact v1.0.174 stdout tail ---")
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

    print("--- dependency classification ---")
    print(f"categories:                   {classification['categories']}")
    print(f"recommended repair:           {classification['recommended_repair']}")
    print(f"rationale:                    {classification['rationale']}")
    print()

    blockers = []

    if frame is None:
        blockers.append("v1174_traceback_frame_not_recovered")

    if stmt is None:
        blockers.append("v1174_exact_failing_statement_not_recovered")

    ready = not blockers

    if ready:
        decision = "EXACT_HISTORICAL_STAGE04A_RUNTIME_DEPENDENCY_ATTRIBUTED"
        next_gate = classification["recommended_repair"]
    else:
        decision = "HISTORICAL_STAGE04A_RUNTIME_DEPENDENCY_ATTRIBUTION_INCOMPLETE"
        next_gate = "USE_FULL_V1174_STDERR_FOR_MANUAL_EXACT_REPAIR"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    attribution = {
        "artifact_type": "signalforge_historical_stage04a_runtime_dependency_attribution",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "historical_request_rows": v174.get("historical_request_rows"),
        "historical_request_symbols": v174.get("historical_request_symbols"),
        "traceback": tb,
        "selected_frame": frame,
        "failing_statement": stmt,
        "enclosing_function": fn,
        "source_context": context,
        "classification": classification,
        "v174_stdout": stdout,
        "v174_stderr": stderr,
        "v174_patch_evidence": evidence174.get("patch_evidence"),
        "v174_current_search_request_binding": evidence174.get(
            "current_search_request_binding"
        ),
    }

    attribution_path = out_dir / "historical_stage04a_runtime_dependency_attribution_v1175.json"
    attribution_path.write_text(
        json.dumps(attribution, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_historical_stage04a_runtime_dependency_attribution_contract",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "new_historical_run_used": False,
        "source_execution_used": False,
        "v174_patcher_considered_passed": True,
        "historical_request_binding_considered_passed": True,
        "repair_scope": "exact_v1174_runtime_dependency_only",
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

    contract_path = out_dir / "historical_stage04a_runtime_dependency_contract_v1175.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_historical_stage04a_runtime_dependency_attribution_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "target_date": TARGET_DATE,
        "historical_request_rows": v174.get("historical_request_rows"),
        "historical_request_symbols": v174.get("historical_request_symbols"),
        "exception_type": tb.get("exception_type"),
        "exception_message": tb.get("exception_message"),
        "failure_file": frame.get("file") if frame else None,
        "failure_line": frame.get("line") if frame else None,
        "failure_function": frame.get("function") if frame else None,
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

    summary_path = out_dir / "historical_stage04a_runtime_dependency_summary_v1175.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"target_date:                  {TARGET_DATE}")
    print(f"historical_request_rows:      {summary['historical_request_rows']}")
    print(f"historical_request_symbols:   {summary['historical_request_symbols']}")
    print(f"exception_type:               {summary['exception_type']}")
    print(f"exception_message:            {summary['exception_message']}")
    print(f"failure_file:                 {summary['failure_file']}")
    print(f"failure_line:                 {summary['failure_line']}")
    print(f"failure_function:             {summary['failure_function']}")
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
