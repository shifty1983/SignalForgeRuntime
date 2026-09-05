from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import importlib.util
import json
import math
import os
import subprocess
import symtable
import builtins
import inspect
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


DAY = "2026-08-27"
HIST_COMMIT = "da0c8e5107cb8c6a133d5ce4db21fbb60017712a"
HIST_EXPORTER = "tools/quantconnect/signalforge_daily_eod_research_export_combined.py"
TARGET_RETENTION_FUNCTION = "retain_option_rows"

STAGE04_RUNNER_REL = Path(
    "tools/workflow/eligibility/run_stage04_feature_native_eligibility_v1065.py"
)
CANDIDATE_REL = Path(
    "artifacts/current_run/04_strategy_family_eligibility/"
    "signalforge_feature_native_strategy_candidate_basis_v1.jsonl"
)
CURRENT_PREFLIGHT_REL = Path(
    "artifacts/current_run/05_construction/preflight/"
    "construction_preflight_summary.json"
)
OPTION_ROOT_REL = Path(
    "data/canonical/signalforge_pipeline/00_qc_source_root/source_normalized/"
    "options_data/thetadata_option_normalized_authority_v1576"
)

HIST_MODULE = "signalforge.engines.strategy_selection.all_rule_compliant_structure_universe"
LEG_MODULE = "signalforge.engines.strategy_selection.leg_selection"
ALIGN_MODULE = "signalforge.engines.strategy_selection.leg_execution_rule_alignment"

GENERAL_LIMIT = 100
REQUIREMENT_LIMIT = 100
TOTAL_LIMIT = 200
MAX_SPREAD_PCT = 0.5
EXIT_BUFFER_DAYS = 1
WORKERS = 10


def git_show(repo: Path, commit: str, path: str) -> str:
    cp = subprocess.run(
        ["git", "show", f"{commit}:{path}"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return cp.stdout


def extract_historical_retention(source: str):
    """
    Extract retain_option_rows() and only its true module-scope dependencies.

    v1.0.96 incorrectly treated every loaded Name inside the function body as
    a global dependency. That caused local variables such as `manifest` to be
    resolved against unrelated top-level assignments later in the exporter.

    v1.0.97 uses Python's symbol table, so only names marked GLOBAL by the
    historical function scope are followed.
    """
    tree = ast.parse(source)

    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assignments: dict[str, ast.AST] = {}
    assignment_nodes: dict[str, ast.AST] = {}
    imports_by_name: dict[str, ast.AST] = {}

    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assignments[target.id] = node.value
                    assignment_nodes[target.id] = node
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            assignments[node.target.id] = node.value
            assignment_nodes[node.target.id] = node
        elif isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                imports_by_name[bound] = node
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                bound = alias.asname or alias.name
                imports_by_name[bound] = node

    if TARGET_RETENTION_FUNCTION not in functions:
        raise RuntimeError(
            f"{TARGET_RETENTION_FUNCTION} absent from historical exporter"
        )

    root_table = symtable.symtable(
        source,
        HIST_EXPORTER,
        "exec",
    )

    def find_function_table(name: str, lineno: int):
        stack = list(root_table.get_children())
        while stack:
            table = stack.pop()
            if (
                table.get_type() == "function"
                and table.get_name() == name
                and table.get_lineno() == lineno
            ):
                return table
            stack.extend(table.get_children())
        raise RuntimeError(
            f"could not resolve historical symbol table for {name} line {lineno}"
        )

    def function_global_refs(name: str) -> set[str]:
        node = functions[name]
        table = find_function_table(name, node.lineno)
        refs = set()
        for symbol in table.get_symbols():
            if symbol.is_referenced() and symbol.is_global():
                refs.add(symbol.get_name())
        return refs

    def expression_load_names(node: ast.AST | None) -> set[str]:
        if node is None:
            return set()
        return {
            child.id
            for child in ast.walk(node)
            if isinstance(child, ast.Name)
            and isinstance(child.ctx, ast.Load)
        }

    included_functions: set[str] = set()
    required_assignments: set[str] = set()
    required_import_names: set[str] = set()
    unresolved_globals: set[str] = set()
    function_queue = [TARGET_RETENTION_FUNCTION]
    assignment_queue: list[str] = []

    builtin_names = set(dir(builtins))

    def resolve_global_name(name: str):
        if name in functions:
            if name not in included_functions:
                function_queue.append(name)
            return
        if name in assignments:
            if name not in required_assignments:
                assignment_queue.append(name)
            return
        if name in imports_by_name:
            required_import_names.add(name)
            return
        if name in builtin_names:
            return
        # Names injected by the extraction harness.
        if name in {
            "math",
            "Counter",
            "defaultdict",
            "date",
            "datetime",
            "time",
            "timedelta",
            "timezone",
            "Any",
            "Iterable",
            "Mapping",
        }:
            return
        unresolved_globals.add(name)

    while function_queue or assignment_queue:
        while function_queue:
            name = function_queue.pop()
            if name in included_functions:
                continue
            included_functions.add(name)
            for ref in function_global_refs(name):
                resolve_global_name(ref)

        while assignment_queue:
            name = assignment_queue.pop()
            if name in required_assignments:
                continue
            required_assignments.add(name)
            for ref in expression_load_names(assignments.get(name)):
                resolve_global_name(ref)

    # Resolve any helper functions/constants discovered while walking assignments.
    while function_queue or assignment_queue:
        while function_queue:
            name = function_queue.pop()
            if name in included_functions:
                continue
            included_functions.add(name)
            for ref in function_global_refs(name):
                resolve_global_name(ref)
        while assignment_queue:
            name = assignment_queue.pop()
            if name in required_assignments:
                continue
            required_assignments.add(name)
            for ref in expression_load_names(assignments.get(name)):
                resolve_global_name(ref)

    if unresolved_globals:
        raise RuntimeError(
            "historical retention extraction has unresolved true global "
            f"dependencies: {sorted(unresolved_globals)}"
        )

    # Include each historical import statement at most once. This preserves
    # aliases exactly where the historical retention code depends on them.
    import_nodes = []
    seen_import_locations = set()
    for name in sorted(required_import_names):
        node = imports_by_name[name]
        loc = (getattr(node, "lineno", None), getattr(node, "col_offset", None))
        if loc not in seen_import_locations:
            seen_import_locations.add(loc)
            import_nodes.append(node)
    import_nodes.sort(key=lambda n: n.lineno)

    assignment_node_set = {
        id(assignment_nodes[name]): assignment_nodes[name]
        for name in required_assignments
    }
    ordered_assignments = sorted(
        assignment_node_set.values(),
        key=lambda n: n.lineno,
    )

    ordered_functions = sorted(
        (functions[name] for name in included_functions),
        key=lambda n: n.lineno,
    )

    pieces = ["from __future__ import annotations"]
    pieces.extend(
        ast.get_source_segment(source, node)
        for node in import_nodes
    )
    pieces.extend(
        ast.get_source_segment(source, node)
        for node in ordered_assignments
    )
    pieces.extend(
        ast.get_source_segment(source, node)
        for node in ordered_functions
    )
    module_source = "\n\n".join(piece for piece in pieces if piece) + "\n"

    namespace: dict[str, Any] = {}
    exec(
        compile(module_source, "<historical_qc_retention_v1097>", "exec"),
        namespace,
    )

    fn = namespace.get(TARGET_RETENTION_FUNCTION)
    if not callable(fn):
        raise RuntimeError("failed to compile historical retain_option_rows")

    return fn, {
        "historical_commit": HIST_COMMIT,
        "historical_exporter": HIST_EXPORTER,
        "target_function": TARGET_RETENTION_FUNCTION,
        "target_signature": str(inspect.signature(fn)),
        "function_names": sorted(included_functions),
        "global_assignment_names": sorted(required_assignments),
        "historical_import_names": sorted(required_import_names),
        "unresolved_true_globals": sorted(unresolved_globals),
        "extracted_source_sha256": hashlib.sha256(
            module_source.encode("utf-8")
        ).hexdigest(),
        "extracted_source": module_source,
    }


def invoke_historical_retention(
    fn,
    option_rows: list[dict[str, Any]],
    *,
    bundle: dict[str, Any],
):
    """
    Bind only arguments actually present in the exact historical function
    signature. Fail rather than guessing if its required contract differs.
    """
    signature = inspect.signature(fn)
    params = signature.parameters

    candidate_kwargs = {
        "bundle": bundle,
        "general_limit": GENERAL_LIMIT,
        "requirement_limit": REQUIREMENT_LIMIT,
        "total_limit": TOTAL_LIMIT,
    }

    accepts_varkw = any(
        p.kind == inspect.Parameter.VAR_KEYWORD
        for p in params.values()
    )
    kwargs = {
        key: value
        for key, value in candidate_kwargs.items()
        if accepts_varkw or key in params
    }

    try:
        bound = signature.bind(option_rows, **kwargs)
    except TypeError as exc:
        raise RuntimeError(
            "historical retain_option_rows signature cannot be bound by the "
            f"replay contract; signature={signature}; kwargs={sorted(kwargs)}; "
            f"error={exc}"
        ) from exc

    return fn(*bound.args, **bound.kwargs)


def load_stage04(repo: Path):
    path = repo / STAGE04_RUNNER_REL
    spec = importlib.util.spec_from_file_location("_sf_stage04_v1065_v1097", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not import {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return obj


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                obj = json.loads(line)
                if isinstance(obj, dict):
                    rows.append(obj)
    return rows


def first(row: dict[str, Any], names: tuple[str, ...]):
    for name in names:
        value = row.get(name)
        if value not in (None, ""):
            return value
    return None


def finite(value: Any):
    if value is None or isinstance(value, bool):
        return None
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def canonical_right(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"c", "call"} or text.endswith(".call"):
        return "call"
    if text in {"p", "put"} or text.endswith(".put"):
        return "put"
    return text


def calendar_dte(expiration: Any) -> int | None:
    text = str(expiration or "")[:10]
    if not text:
        return None
    try:
        return (date.fromisoformat(text) - date.fromisoformat(DAY)).days
    except ValueError:
        return None


def stage04_stream_paths(root: Path, symbol: str) -> dict[str, Path]:
    normalized = root / "normalized"
    return {
        s: normalized / s / f"symbol={symbol}" / "year=2026" / "q=3.ndjson.zst"
        for s in ("at_time_quote", "greeks_eod", "open_interest")
    }


def historical_option_row(symbol: str, raw: dict[str, Any]) -> dict[str, Any] | None:
    expiration = str(first(raw, ("expiration", "expiration_date")) or "")[:10]
    strike = finite(first(raw, ("strike", "strike_price")))
    right = canonical_right(
        first(raw, ("right", "option_right", "put_call", "call_put"))
    )
    if not expiration or strike is None or right not in {"call", "put"}:
        return None

    option_symbol = str(
        first(
            raw,
            ("option_symbol", "contract_symbol", "occ_symbol", "symbol_id", "contract_id"),
        )
        or f"{symbol}|{expiration}|{strike:.8f}|{right}"
    )

    bid = finite(first(raw, ("bid", "bid_price")))
    ask = finite(first(raw, ("ask", "ask_price")))
    mid = (
        (bid + ask) / 2.0
        if bid is not None and ask is not None
        else None
    )
    dte = calendar_dte(expiration)

    row = dict(raw)
    row.update(
        {
            "option_symbol": option_symbol,
            "contract_symbol": option_symbol,
            "contract_id": option_symbol,
            "symbol": symbol,
            "underlying_symbol": symbol,
            "decision_date": DAY,
            "date": DAY,
            "quote_date": DAY,
            "observation_date": DAY,
            "expiration": expiration,
            "expiration_date": expiration,
            "dte": dte,
            "days_to_expiration": dte,
            "strike": strike,
            "right": right,
            "option_right": right,
            "bid": bid,
            "ask": ask,
            "mid": mid,
            "mid_price": mid,
            "delta": finite(first(raw, ("delta",))),
            "gamma": finite(first(raw, ("gamma",))),
            "theta": finite(first(raw, ("theta",))),
            "vega": finite(first(raw, ("vega",))),
            "implied_volatility": finite(
                first(raw, ("implied_volatility", "implied_vol", "iv"))
            ),
            "open_interest": finite(first(raw, ("open_interest", "oi"))),
            "volume": finite(first(raw, ("volume",))),
        }
    )

    if row.get("moneyness") in (None, ""):
        m = finite(first(raw, ("moneyness", "strike_to_spot", "strike_spot_ratio")))
        if m is not None:
            row["moneyness"] = m

    if row.get("spread_pct") in (None, "") and bid is not None and ask is not None:
        midpoint = (bid + ask) / 2.0
        if midpoint > 0:
            row["spread_pct"] = (ask - bid) / midpoint

    return row


def allowed_holdings(row: dict[str, Any]) -> list[int]:
    value = row.get("allowed_holding_period_days")
    if not isinstance(value, list):
        raise RuntimeError("allowed_holding_period_days is not list-valued")
    out = []
    for item in value:
        if isinstance(item, bool):
            continue
        try:
            h = int(item)
        except (TypeError, ValueError):
            continue
        if h > 0 and h not in out:
            out.append(h)
    return out


def expand_candidate(raw: dict[str, Any], holding: int) -> dict[str, Any]:
    c = dict(raw)
    c["holding_period_days"] = holding
    c["decision_date"] = DAY
    c["date"] = DAY
    for key in ("strategy_candidate_id", "candidate_row_id", "source_strategy_candidate_id"):
        c.pop(key, None)
    return c


def worker(
    repo_text: str,
    symbol: str,
    candidate_rows: list[dict[str, Any]],
    option_rows: list[dict[str, Any]],
):
    repo = Path(repo_text)
    src = str(repo / "src")
    if src not in os.sys.path:
        os.sys.path.insert(0, src)

    hist = importlib.import_module(HIST_MODULE)
    leg = importlib.import_module(LEG_MODULE)
    align = importlib.import_module(ALIGN_MODULE)
    strategy_map = dict(align.load_default_base_strategy_map())

    strategy_counts = Counter()
    holding_counts = Counter()
    states = Counter()
    reasons = Counter()
    per_candidate = []

    for raw in candidate_rows:
        for holding in allowed_holdings(raw):
            c = expand_candidate(raw, holding)
            result = hist.summarize_candidate_structures(
                c,
                option_rows,
                strategy_map=strategy_map,
                max_spread_pct=MAX_SPREAD_PCT,
                exit_buffer_days=EXIT_BUFFER_DAYS,
                sample_limit=1,
                leg_selection_module=leg,
                alignment_module=align,
            )
            strategy = str(c.get("strategy") or "")
            count = int(result.structure_count)
            strategy_counts[strategy] += count
            holding_counts[f"{strategy}|{holding}"] += count
            states[str(result.enumeration_state)] += 1
            reasons.update(str(x) for x in (result.block_reasons or ()))
            per_candidate.append(
                {
                    "current_strategy_candidate_basis_id": raw.get(
                        "strategy_candidate_basis_id"
                    ),
                    "historical_candidate_id": hist.candidate_id(c),
                    "symbol": symbol,
                    "strategy": strategy,
                    "holding_period_days": holding,
                    "acquisition_retained_option_count": len(option_rows),
                    "structure_count": count,
                    "enumeration_state": str(result.enumeration_state),
                    "block_reasons": list(result.block_reasons or ()),
                }
            )

    return {
        "symbol": symbol,
        "option_count": len(option_rows),
        "strategy_counts": dict(strategy_counts),
        "holding_counts": dict(holding_counts),
        "state_counts": dict(states),
        "reason_counts": dict(reasons),
        "per_candidate": per_candidate,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    src_path = repo / "src"
    if str(src_path) not in os.sys.path:
        os.sys.path.insert(0, str(src_path))

    historical_exporter_source = git_show(repo, HIST_COMMIT, HIST_EXPORTER)
    retain_option_rows, retention_contract = extract_historical_retention(
        historical_exporter_source
    )

    stage04 = load_stage04(repo)
    candidates = read_jsonl(repo / CANDIDATE_REL)
    if len(candidates) != 360:
        raise RuntimeError(f"expected 360 Stage04 rows; got {len(candidates)}")

    by_symbol_candidates = defaultdict(list)
    for row in candidates:
        symbol = str(row.get("symbol") or "").upper()
        if symbol:
            by_symbol_candidates[symbol].append(row)

    if len(by_symbol_candidates) != 36:
        raise RuntimeError(
            f"expected 36 Stage04 symbols; got {len(by_symbol_candidates)}"
        )

    expanded_count = sum(len(allowed_holdings(r)) for r in candidates)
    if expanded_count != 1368:
        raise RuntimeError(
            f"expected 1,368 historical-style candidate instances; got {expanded_count}"
        )

    preflight = read_json(repo / CURRENT_PREFLIGHT_REL)
    current_stage05_structures = int(
        preflight.get("total_rule_compliant_structure_count") or 0
    )
    current_adapted_contracts = int(
        preflight.get("adapted_option_contract_count") or 0
    )

    option_root = repo / OPTION_ROOT_REL

    per_symbol_retention = {}
    retained_by_symbol = {}
    raw_total = 0
    historical_schema_total = 0
    hard_filter_pass_total = 0
    retained_total = 0
    rejection_counts = Counter()

    print("--- historical acquisition surface -> current cardinality replay v1.0.97 ---")
    print(f"decision date:                  {DAY}")
    print(f"historical acquisition commit: {HIST_COMMIT}")
    print(f"historical exporter:            {HIST_EXPORTER}")
    print(f"retention function:             {TARGET_RETENTION_FUNCTION}")
    print(f"retention source sha256:        {retention_contract['extracted_source_sha256']}")
    print(
        "retention helper closure:      "
        + ", ".join(retention_contract["function_names"])
    )
    print(f"retention signature:            {retention_contract['target_signature']}")
    print(
        "retention globals:              "
        + ", ".join(retention_contract["global_assignment_names"])
    )
    print(f"Stage04 basis rows:             {len(candidates)}")
    print(f"historical-style candidates:    {expanded_count}")
    print(f"Stage04 symbols:                {len(by_symbol_candidates)}")
    print(f"current Stage05 structures:     {current_stage05_structures:,}")
    print(f"current Stage05 contracts:      {current_adapted_contracts:,}")
    print("requirements at acquisition:    empty")
    print(f"general/requirement/total caps: {GENERAL_LIMIT}/{REQUIREMENT_LIMIT}/{TOTAL_LIMIT}")
    print("source mutation:                none")
    print()

    for symbol in sorted(by_symbol_candidates):
        paths = stage04_stream_paths(option_root, symbol)
        q = stage04.zrows(paths["at_time_quote"], DAY)
        g = stage04.zrows(paths["greeks_eod"], DAY)
        oi = stage04.zrows(paths["open_interest"], DAY)
        merged, chain_stats = stage04.chain_rows(symbol, q, g, oi)
        raw_total += len(merged)

        historical_rows = []
        seen = set()
        for raw in merged:
            row = historical_option_row(symbol, raw)
            if row is None:
                continue
            key = (
                row["option_symbol"],
                row["expiration"],
                row["strike"],
                row["right"],
            )
            if key in seen:
                continue
            seen.add(key)
            historical_rows.append(row)

        historical_schema_total += len(historical_rows)

        bundle = {
            "contract": "dated_symbol_contract_requirement_bundle",
            "symbol": symbol,
            "decision_date": DAY,
            "source_boundary": "historical_v2_structural_surface_current_replay",
            "strategies": [],
            "strategy_contracts": [],
            "retention_requirements": [],
        }

        result = invoke_historical_retention(
            retain_option_rows,
            historical_rows,
            bundle=bundle,
        )
        retained = list(result.get("retained_rows") or [])
        manifest = dict(result.get("manifest") or {})

        hard_filter_pass_total += int(manifest.get("hard_filter_pass_count") or 0)
        retained_total += len(retained)
        rejection_counts.update(
            {
                str(k): int(v)
                for k, v in (
                    manifest.get("hard_filter_rejection_counts") or {}
                ).items()
            }
        )

        retained_by_symbol[symbol] = retained
        per_symbol_retention[symbol] = {
            "raw_merged_count": len(merged),
            "historical_schema_count": len(historical_rows),
            "hard_filter_pass_count": int(
                manifest.get("hard_filter_pass_count") or 0
            ),
            "general_selected_count": int(
                manifest.get("general_selected_count") or 0
            ),
            "requirement_selected_count": int(
                manifest.get("requirement_selected_count") or 0
            ),
            "retained_count": len(retained),
            "retention_manifest": manifest,
            "chain_stats": chain_stats,
        }

    if retained_total == 0:
        raise RuntimeError(
            "historical acquisition retention produced zero current rows; "
            f"rejections={dict(rejection_counts)}; do not interpret cardinality"
        )

    print("--- acquisition population compact ---")
    print(f"raw current merged contracts:       {raw_total:,}")
    print(f"historical-schema current contracts:{historical_schema_total:,}")
    print(f"hard-filter passing contracts:      {hard_filter_pass_total:,}")
    print(f"final retained contracts:           {retained_total:,}")
    print(
        f"retained contracts/symbol-date:     "
        f"{retained_total / len(by_symbol_candidates):,.3f}"
    )
    print(
        f"current Stage05 / retained density: "
        f"{current_adapted_contracts / retained_total:,.3f}x"
    )
    print("hard-filter rejection counts:")
    for reason, count in sorted(
        rejection_counts.items(), key=lambda kv: (-kv[1], kv[0])
    ):
        print(f"  {reason:<40} {count:>10,}")
    print()

    results = []
    with ProcessPoolExecutor(max_workers=WORKERS) as ex:
        futures = {
            ex.submit(
                worker,
                str(repo),
                symbol,
                by_symbol_candidates[symbol],
                retained_by_symbol[symbol],
            ): symbol
            for symbol in sorted(by_symbol_candidates)
        }
        done = 0
        for fut in as_completed(futures):
            results.append(fut.result())
            done += 1
            if done % 5 == 0 or done == len(futures):
                print(
                    f"historical acquisition cardinality symbols: "
                    f"{done}/{len(futures)}"
                )

    strategy_counts = Counter()
    holding_counts = Counter()
    states = Counter()
    reasons = Counter()
    per_candidate = []

    for result in results:
        strategy_counts.update(result["strategy_counts"])
        holding_counts.update(result["holding_counts"])
        states.update(result["state_counts"])
        reasons.update(result["reason_counts"])
        per_candidate.extend(result["per_candidate"])

    total_structures = sum(strategy_counts.values())
    ratio = (
        current_stage05_structures / total_structures
        if total_structures
        else None
    )

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = (
        repo
        / "artifacts"
        / f"historical_acquisition_surface_current_cardinality_v1097_{stamp}"
    )
    out_dir.mkdir(parents=True, exist_ok=False)

    report = {
        "audit": "signalforge_historical_acquisition_surface_current_cardinality_replay_v1_0_96",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "decision_date": DAY,
        "mutation": "none",
        "v1096_extractor_bug": (
            "v1.0.96 treated local Name loads as module globals and therefore "
            "mistook the local retention manifest variable for an unrelated "
            "top-level exporter manifest assignment. v1.0.97 uses Python "
            "symbol-table scope resolution."
        ),
        "retention_contract": retention_contract,
        "acquisition_bundle_contract": {
            "requirements": [],
            "general_limit": GENERAL_LIMIT,
            "requirement_limit": REQUIREMENT_LIMIT,
            "total_limit": TOTAL_LIMIT,
        },
        "population": {
            "raw_current_merged_contracts": raw_total,
            "historical_schema_current_contracts": historical_schema_total,
            "hard_filter_pass_contracts": hard_filter_pass_total,
            "final_retained_contracts": retained_total,
            "retained_contracts_per_symbol_date": (
                retained_total / len(by_symbol_candidates)
            ),
            "current_stage05_contracts": current_adapted_contracts,
            "current_stage05_to_retained_density_ratio": (
                current_adapted_contracts / retained_total
            ),
            "hard_filter_rejection_counts": dict(rejection_counts),
            "per_symbol": per_symbol_retention,
        },
        "cardinality": {
            "current_stage05_structure_count": current_stage05_structures,
            "historical_acquisition_then_historical_semantic_structure_count": (
                total_structures
            ),
            "current_to_replay_ratio": ratio,
            "strategy_counts": dict(sorted(strategy_counts.items())),
            "strategy_holding_counts": dict(sorted(holding_counts.items())),
            "enumeration_state_counts": dict(sorted(states.items())),
            "block_reason_counts": dict(sorted(reasons.items())),
        },
        "per_candidate": per_candidate,
    }

    report_path = (
        out_dir
        / "signalforge_historical_acquisition_surface_current_cardinality_v1097.json"
    )
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )

    print()
    print("--- historical-acquisition current-cardinality compact ---")
    print(f"current Stage05 structures:         {current_stage05_structures:,}")
    print(f"historical-acquisition structures:  {total_structures:,}")
    if ratio is not None:
        print(f"current / historical-acquisition:   {ratio:,.3f}x")
    print(f"current Stage05 contracts:          {current_adapted_contracts:,}")
    print(f"historical-acquisition contracts:   {retained_total:,}")
    print(
        f"contract density reduction:         "
        f"{current_adapted_contracts / retained_total:,.3f}x"
    )
    print()

    print("--- structures by strategy ---")
    for strategy, count in sorted(
        strategy_counts.items(), key=lambda kv: (-kv[1], kv[0])
    ):
        print(f"{strategy:<28} {count:>18,}")

    print()
    print("--- enumeration states ---")
    for state, count in sorted(states.items(), key=lambda kv: (-kv[1], kv[0])):
        print(f"{state:<40} {count:>8,}")

    print()
    print("--- block reasons ---")
    if reasons:
        for reason, count in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0])):
            print(f"{reason:<50} {count:>8,}")
    else:
        print("NONE")

    print()
    print(f"full report: {report_path}")
    print(
        "next action: if the recovered historical acquisition surface restores "
        "tractable cardinality, make this option-population contract an explicit "
        "pre-Construction stage and rebuild Stage05 as the full 20-strategy "
        "grammar/risk engine rather than embedding arbitrary caps in Construction."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
