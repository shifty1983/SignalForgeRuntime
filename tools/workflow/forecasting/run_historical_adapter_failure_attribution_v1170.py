
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.170"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V169_EVIDENCE_REL = Path(
    "artifacts/current_run/04_bounded_historical_surface_adapter_canary_v1169/"
    "bounded_historical_surface_adapter_canary_evidence_v1169.json"
)
V169_SUMMARY_REL = Path(
    "artifacts/current_run/04_bounded_historical_surface_adapter_canary_v1169/"
    "bounded_historical_surface_adapter_canary_summary_v1169.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_adapter_failure_attribution_v1170"
)

TARGET_DATE = "2026-07-10"
TARGET_COMPACT = "20260710"

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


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
            "source_line": (
                lines[i + 1].strip()
                if i + 1 < len(lines)
                else None
            ),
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

        if f == source_norm or f.endswith(source_rel_norm):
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


def source_context(path: Path, line_no: int, radius: int = 24) -> dict[str, Any]:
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
        key=lambda n: (
            getattr(n, "end_lineno") - getattr(n, "lineno")
        )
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


def classify(
    traceback: dict[str, Any],
    statement: dict[str, Any] | None,
    function: dict[str, Any] | None,
    stderr: str,
    stdout: str,
) -> dict[str, Any]:
    blob = "\n".join([
        traceback.get("exception_type") or "",
        traceback.get("exception_message") or "",
        (statement or {}).get("source") or "",
        (function or {}).get("source") or "",
        stderr or "",
        stdout or "",
    ]).lower()

    categories = []
    evidence = []

    rules = [
        (
            "historical_authority_partition_missing",
            (
                "no authority",
                "authority file",
                "no files",
                "missing partition",
                "no matching",
                "not found",
                "filenotfound",
            ),
        ),
        (
            "date_parameterization_incomplete",
            (
                "2026-08-27",
                "20260827",
                "current date",
                "decision date",
                "quote date",
                "target date",
            ),
        ),
        (
            "date_path_format_mismatch",
            (
                "2026-07-10",
                "20260710",
                "strftime",
                "yyyymmdd",
                "%y%m%d",
                "%y-%m-%d",
                "partition path",
            ),
        ),
        (
            "no_rows_for_requested_date",
            (
                "0 rows",
                "zero rows",
                "no rows",
                "no contracts",
                "empty",
                "row_count",
            ),
        ),
        (
            "worker_runtime_failure",
            (
                "worker",
                "processpool",
                "future",
                "traceback",
                "executor",
            ),
        ),
        (
            "schema_or_merge_failure",
            (
                "merge",
                "column",
                "keyerror",
                "schema",
                "duplicate",
                "join",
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

    if (
        "historical_authority_partition_missing" in categories
        and "date_parameterization_incomplete" not in categories
    ):
        repair = "PROBE_NEAREST_PROVEN_HISTORICAL_AUTHORITY_DATE_WITH_SAME_ADAPTER"
        rationale = (
            "The accepted adapter appears to be functioning, but the requested "
            "historical date cannot be resolved to its authority inputs. Test a "
            "small date inventory around the proven anchor rather than changing "
            "adapter semantics."
        )
    elif "date_parameterization_incomplete" in categories:
        repair = "PARAMETERIZE_ONLY_THE_ADDITIONAL_PROVEN_CURRENT_DATE_DEPENDENCY"
        rationale = (
            "A remaining current-date assumption is present in the accepted "
            "producer path. Patch only the exact dependency shown by the traceback."
        )
    elif "date_path_format_mismatch" in categories:
        repair = "RECONCILE_TARGET_DATE_TO_ACCEPTED_AUTHORITY_PARTITION_FORMAT"
        rationale = (
            "The historical date is reaching the producer but not the authority "
            "layout in the format expected by the accepted loader."
        )
    elif "no_rows_for_requested_date" in categories:
        repair = "TEST_NEAREST_AVAILABLE_DATE_AND_RECOVER_HISTORICAL_DATE_COVERAGE"
        rationale = (
            "The adapter ran far enough to resolve the requested date but found no "
            "usable contracts. Recover available historical dates before panel build."
        )
    elif "schema_or_merge_failure" in categories:
        repair = "REPAIR_ONLY_HISTORICAL_SCHEMA_OR_JOIN_DIFFERENCE"
        rationale = (
            "The historical authority differs structurally from the current-date "
            "path. Preserve the accepted loader and repair only the proven merge/schema "
            "difference."
        )
    else:
        repair = "REPAIR_ONLY_EXACT_V1169_FAILING_STATEMENT"
        rationale = (
            "The saved traceback does not prove a broader category. Use the exact "
            "failing statement as the sole repair scope."
        )

    return {
        "categories": categories,
        "evidence": evidence,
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
        "v169_evidence": repo / V169_EVIDENCE_REL,
        "v169_summary": repo / V169_SUMMARY_REL,
        "workflow": repo / WORKFLOW_STATUS_REL,
    }

    for label, path in required.items():
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    v169 = read_json(required["v169_summary"])

    if v169.get("decision") != "BOUNDED_HISTORICAL_SURFACE_ADAPTER_CANARY_BLOCKED":
        raise RuntimeError("v1.0.169 did not establish blocked historical canary")

    if v169.get("shadow_returncode") != 1:
        raise RuntimeError(
            f"v1.0.169 return code was not 1: {v169.get('shadow_returncode')}"
        )

    workflow = read_json(required["workflow"])
    if workflow.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")

    free_gib = shutil.disk_usage(repo).free / (1024**3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    evidence169 = read_json(required["v169_evidence"])
    stderr = evidence169.get("stderr") or ""
    stdout = evidence169.get("stdout") or ""

    if not stderr.strip():
        raise RuntimeError("v1.0.169 saved evidence contains no stderr")

    tb = parse_traceback(stderr)
    frame = select_frame(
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

        # Historical temporary script was written beside accepted producer.
        # Map it back to the accepted source for source-context interpretation.
        if (
            frame_path.name.startswith(
                "_run_exact_current_option_chain_materialization_v1120_"
            )
            or norm_path(str(frame_path)).endswith(norm_path(str(SOURCE_REL)))
        ):
            frame_path = required["source"]

        if frame_path.is_file():
            context = source_context(
                frame_path,
                frame["line"],
            )
            fn = enclosing_function(
                frame_path,
                frame["line"],
            )
            stmt = failing_statement(
                frame_path,
                frame["line"],
            )

    classification = classify(
        tb,
        stmt,
        fn,
        stderr,
        stdout,
    )

    print("--- historical adapter failure attribution v1.0.170 ---")
    print(f"historical canary date:       {TARGET_DATE}")
    print("new historical run:           NO")
    print("source execution:             NO")
    print("evidence source:              v1.0.169 saved stderr/stdout")
    print("repair scope:                 exact historical failure only")
    print("Forecast mutation:            NO")
    print("Construction mutation:        NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- exact v1.0.169 stderr ---")
    print(stderr)
    print()

    print("--- exact v1.0.169 stdout tail ---")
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

    print("--- historical failure classification ---")
    print(f"categories:                   {classification['categories']}")
    print(f"recommended repair:           {classification['recommended_repair']}")
    print(f"rationale:                    {classification['rationale']}")
    print()

    blockers = []

    if frame is None:
        blockers.append("historical_traceback_frame_not_recovered")

    if stmt is None:
        blockers.append("historical_exact_failing_statement_not_recovered")

    ready = not blockers

    if ready:
        decision = "EXACT_HISTORICAL_ADAPTER_FAILURE_ATTRIBUTED"
        next_gate = classification["recommended_repair"]
    else:
        decision = "HISTORICAL_ADAPTER_FAILURE_ATTRIBUTION_INCOMPLETE"
        next_gate = "USE_FULL_V1169_STDERR_FOR_MANUAL_EXACT_REPAIR"

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    attribution = {
        "artifact_type": "signalforge_historical_adapter_failure_attribution",
        "runtime_version": VERSION,
        "historical_canary_date": TARGET_DATE,
        "traceback": tb,
        "selected_frame": frame,
        "failing_statement": stmt,
        "enclosing_function": fn,
        "source_context": context,
        "classification": classification,
        "v169_stdout": stdout,
        "v169_stderr": stderr,
        "v169_patch_evidence": evidence169.get("patch_evidence"),
    }

    attribution_path = out_dir / "historical_adapter_failure_attribution_v1170.json"
    attribution_path.write_text(
        json.dumps(
            attribution,
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_historical_adapter_failure_attribution_contract",
        "runtime_version": VERSION,
        "historical_canary_date": TARGET_DATE,
        "source_execution_used": False,
        "new_historical_run_used": False,
        "evidence_source": str(V169_EVIDENCE_REL).replace("\\", "/"),
        "repair_scope": "exact_v1169_historical_failure_only",
        "forecast_mutated": False,
        "construction_mutated": False,
        "valuation_rerun": False,
        "candidate_retention_run": False,
        "strategy_family_eligibility_used": False,
        "workflow_current_mutated": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "historical_adapter_failure_contract_v1170.json"
    contract_path.write_text(
        json.dumps(
            contract,
            indent=2,
            sort_keys=True,
        ) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_historical_adapter_failure_attribution_summary",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": decision,
        "historical_canary_date": TARGET_DATE,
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

    summary_path = out_dir / "historical_adapter_failure_summary_v1170.json"
    summary_path.write_text(
        json.dumps(
            summary,
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {decision}")
    print(f"historical_date:              {TARGET_DATE}")
    print(f"exception_type:               {summary['exception_type']}")
    print(f"exception_message:            {summary['exception_message']}")
    print(f"failure_file:                 {summary['failure_file']}")
    print(f"failure_line:                 {summary['failure_line']}")
    print(f"failure_function:             {summary['failure_function']}")
    print(f"failing_statement_type:       {summary['failing_statement_type']}")
    print(f"failure_categories:           {summary['failure_categories']}")
    print(f"recommended_repair:           {summary['recommended_repair']}")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                     {next_gate}")
    print(f"attribution:                   {attribution_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
