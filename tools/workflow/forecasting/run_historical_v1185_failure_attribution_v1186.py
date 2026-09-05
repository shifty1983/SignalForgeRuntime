
from __future__ import annotations

import argparse
import ast
import json
import re
import shutil
from pathlib import Path
from typing import Any

VERSION = "1.0.186"

SOURCE_REL = Path(
    "tools/workflow/construction/run_exact_current_option_chain_materialization_v1120.py"
)
V185_EVIDENCE_REL = Path(
    "artifacts/current_run/04_load_symbols_date_field_repaired_historical_canary_v1185/"
    "load_symbols_date_field_repaired_historical_canary_evidence_v1185.json"
)
V185_SUMMARY_REL = Path(
    "artifacts/current_run/04_load_symbols_date_field_repaired_historical_canary_v1185/"
    "load_symbols_date_field_repaired_historical_canary_summary_v1185.json"
)
V184_SUMMARY_REL = Path(
    "artifacts/current_run/04_load_symbols_historical_binding_repair_v1184/"
    "load_symbols_historical_binding_repair_summary_v1184.json"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_historical_v1185_failure_attribution_v1186"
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
        "historical_symbol_population_now_nonzero",
        (
            "current symbol count 123",
            "symbol count 123",
            "123 != 193",
        ),
    )
    add(
        "remaining_current_population_invariant",
        (
            "!= 193",
            "expected 193",
            "193",
            "current symbol count",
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

    exact_123_193 = re.search(
        r"current symbol count\s+123\s*!=\s*193",
        msg,
    ) is not None

    if exact_123_193:
        repair = "PARAMETERIZE_ONLY_EXPECTED_SYMBOL_POPULATION_TO_GENUINE_HISTORICAL_123"
        rationale = (
            "The load_symbols repair succeeded: Stage 04a now observes exactly the "
            "genuine historical request population of 123 symbols. The sole remaining "
            "failure at this gate is the accepted current-only expected population 193."
        )
    elif "current symbol count" in msg and "!= 193" in msg:
        repair = "TRACE_OBSERVED_SYMBOL_COUNT_AFTER_LOAD_SYMBOLS_REPAIR_BEFORE_CHANGING_EXPECTATION"
        rationale = (
            "The population assertion remains, but the observed count is not yet "
            "proven to equal the genuine historical population 123."
        )
    elif "no files" in msg or "no rows" in msg or "partition" in msg:
        repair = "TRACE_TARGET_DATE_TO_NORMALIZED_AUTHORITY_PARTITION"
        rationale = (
            "The population gate appears cleared; the next dependency is normalized "
            "option authority coverage for the historical date."
        )
    elif "keyerror" in msg or "schema" in msg or "merge" in msg or "join" in msg:
        repair = "REPAIR_ONLY_EXACT_HISTORICAL_SCHEMA_OR_JOIN_DIFFERENCE"
        rationale = (
            "The load_symbols date repair is no longer the active blocker; repair only "
            "the exact schema/join failure now exposed."
        )
    elif "filenotfound" in msg or "not found" in msg or "missing" in msg:
        repair = "RECOVER_ONLY_EXACT_MISSING_HISTORICAL_ARTIFACT"
        rationale = (
            "The next failure is a missing physical dependency after the load_symbols repair."
        )
    else:
        repair = "REPAIR_ONLY_EXACT_V1185_FAILING_STATEMENT"
        rationale = (
            "No broader dependency class is proven. Keep the next repair scoped to the "
            "exact failing statement from v1.0.185."
        )

    return {
        "categories": categories,
        "category_evidence": evidence,
        "observed_123_vs_193_exactly_proven": exact_123_193,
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
        "v185_evidence": repo / V185_EVIDENCE_REL,
        "v185_summary": repo / V185_SUMMARY_REL,
        "v184_summary": repo / V184_SUMMARY_REL,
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

    v184 = read_json(required["v184_summary"])
    if (
        v184.get("decision")
        != "LOAD_SYMBOLS_HISTORICAL_BINDING_REPAIR_CONTRACT_PROVEN"
    ):
        raise RuntimeError("v1.0.184 binding contract is not proven")

    if v184.get("chosen_date_field") != "as_of":
        raise RuntimeError(
            f"unexpected v1.0.184 date field: {v184.get('chosen_date_field')}"
        )

    if v184.get("chosen_symbol_field") != "symbol":
        raise RuntimeError(
            f"unexpected v1.0.184 symbol field: {v184.get('chosen_symbol_field')}"
        )

    v185 = read_json(required["v185_summary"])
    if (
        v185.get("decision")
        != "LOAD_SYMBOLS_DATE_FIELD_REPAIRED_HISTORICAL_SURFACE_ADAPTER_CANARY_BLOCKED"
    ):
        raise RuntimeError("v1.0.185 did not establish blocked repaired canary")

    if v185.get("shadow_returncode") != 1:
        raise RuntimeError(
            f"unexpected v1.0.185 shadow return code: {v185.get('shadow_returncode')}"
        )

    evidence185 = read_json(required["v185_evidence"])
    stderr = evidence185.get("stderr") or ""
    stdout = evidence185.get("stdout") or ""

    if not stderr.strip():
        raise RuntimeError("v1.0.185 evidence contains no saved stderr")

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
        blockers.append("v1185_traceback_frame_not_recovered")
    if stmt is None:
        blockers.append("v1185_exact_failing_statement_not_recovered")

    ready = not blockers

    if ready:
        decision = "EXACT_V1185_HISTORICAL_FAILURE_ATTRIBUTED"
        next_gate = classification["recommended_repair"]
    else:
        decision = "V1185_HISTORICAL_FAILURE_ATTRIBUTION_INCOMPLETE"
        next_gate = "USE_SAVED_V1185_STDERR_FOR_MANUAL_EXACT_REPAIR"

    print("--- historical v1.0.185 failure attribution v1.0.186 ---")
    print(f"target date:                  {TARGET_DATE}")
    print("v1.0.184 load_symbols field: decision_date -> as_of")
    print("v1.0.185 source launch:       REACHED")
    print("new Stage 04a run:            NO")
    print("accepted source mutation:     NO")
    print("population assertion mutation:NO")
    print("Strategy Family Eligibility: NOT USED")
    print()

    print("--- exact v1.0.185 stderr ---")
    print(stderr)
    print()

    print("--- v1.0.185 stdout tail ---")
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
    print(
        "observed_123_vs_193_proven:   "
        + str(classification["observed_123_vs_193_exactly_proven"])
    )
    print(f"recommended repair:           {classification['recommended_repair']}")
    print(f"rationale:                    {classification['rationale']}")
    print()

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    attribution = {
        "artifact_type": "signalforge_historical_v1185_failure_attribution",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "traceback": tb,
        "selected_frame": frame,
        "mapped_source": str(mapped_source) if mapped_source else None,
        "failing_statement": stmt,
        "enclosing_function": fn,
        "source_context": context,
        "classification": classification,
        "v185_stdout": stdout,
        "v185_stderr": stderr,
        "v185_patch_evidence": evidence185.get("patch_evidence"),
        "v185_load_symbols_date_field_patch": evidence185.get(
            "load_symbols_date_field_patch"
        ),
    }

    attribution_path = out_dir / "historical_v1185_failure_attribution_v1186.json"
    attribution_path.write_text(
        json.dumps(attribution, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_historical_v1185_failure_attribution_contract",
        "runtime_version": VERSION,
        "target_date": TARGET_DATE,
        "new_stage04a_run_used": False,
        "v184_load_symbols_binding_considered_proven": True,
        "v185_load_symbols_date_field_patch_considered_applied": True,
        "repair_scope": "exact_v1185_runtime_failure_only",
        "population_assertion_mutation_allowed": False,
        "accepted_source_mutation_allowed": False,
        "forecast_mutated": False,
        "opportunity_mutated": False,
        "construction_mutated": False,
        "strategy_family_eligibility_used": False,
        "workflow_current_mutated": False,
        "decision": decision,
        "next_gate": next_gate,
    }

    contract_path = out_dir / "historical_v1185_failure_attribution_contract_v1186.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_historical_v1185_failure_attribution_summary",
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
        "observed_123_vs_193_proven": classification[
            "observed_123_vs_193_exactly_proven"
        ],
        "recommended_repair": classification["recommended_repair"],
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": next_gate,
        "attribution": str(attribution_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "historical_v1185_failure_attribution_summary_v1186.json"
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
    print(
        f"observed_123_vs_193_proven:   "
        f"{summary['observed_123_vs_193_proven']}"
    )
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
