from __future__ import annotations

import argparse
import ast
import json
import math
import re
import shutil
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any

VERSION = "1.0.143"
DAY = "2026-08-27"

V142_SUMMARY_REL = Path(
    "artifacts/current_run/04_surface_binding_semantic_reconciliation_v1142/"
    "surface_binding_semantic_reconciliation_summary_v1142.json"
)
V134_SUMMARY_REL = Path(
    "artifacts/current_run/04_producer_native_forecast_semantic_contract_v1134/"
    "producer_native_forecast_semantic_summary_v1134.json"
)
FORECAST_ROWS_REL = Path(
    "artifacts/current_run/02_forecast/02C_frozen_v148/"
    "signalforge_calibrated_forecast_replay_v148.jsonl"
)
WORKFLOW_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)

OUT_DIR_REL = Path(
    "artifacts/current_run/04_surface_target_lineage_trace_v1143"
)

SEEDS = ("skew_forecast", "term_structure_forecast")

SEARCH_ROOTS = (
    Path("src/signalforge/engines/forecasting"),
    Path("src/signalforge/decision_architecture"),
    Path("src/signalforge/engines/opportunity"),
    Path("config"),
    Path("tools/workflow"),
    Path("artifacts/current_run/02_forecast"),
)

TEXT_SUFFIXES = {
    ".py", ".ps1", ".json", ".jsonl", ".md", ".txt",
    ".yaml", ".yml", ".toml", ".csv",
}

MAX_FILE_BYTES = 12_000_000
MAX_TEXT_CONTEXTS_PER_TERM = 80
MAX_AST_EVENTS_PER_TERM = 120
MAX_JSON_HITS_PER_TERM = 120
MAX_BFS_TERMS = 50
MAX_BFS_DEPTH = 3

DISK_FLOOR_GIB = 70.0
DISK_RESERVE_GIB = 5.0

TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")

NOISE = {
    "self", "None", "True", "False", "float", "int", "str", "dict", "list",
    "tuple", "set", "len", "max", "min", "sum", "abs", "round", "value",
    "values", "row", "rows", "result", "results", "output", "outputs",
    "forecast", "forecasts", "data", "item", "items", "field", "fields",
}

SEMANTIC_MARKERS = (
    "target",
    "label",
    "forward",
    "future",
    "change",
    "delta",
    "diff",
    "absolute",
    "level",
    "factor",
    "score",
    "normalized",
    "standardized",
    "zscore",
    "inverse_transform",
    "calibrat",
    "residual",
    "horizon",
)


def read_json(path: Path) -> dict[str, Any]:
    obj = json.loads(path.read_text(encoding="utf-8-sig", errors="ignore"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected object: {path}")
    return obj


def read_jsonl(path: Path, limit: int | None = None) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise RuntimeError(f"{path}:{line_no}: row not object")
            rows.append(obj)
            if limit is not None and len(rows) >= limit:
                break
    return rows


def safe_text(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def context(lines: list[str], lineno: int, radius: int = 5) -> list[str]:
    i = max(0, lineno - 1)
    return lines[max(0, i-radius):min(len(lines), i+radius+1)]


def expr_text(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    try:
        return ast.unparse(node)
    except Exception:
        return None


def dotted_name(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        left = dotted_name(node.value)
        return f"{left}.{node.attr}" if left else node.attr
    if isinstance(node, ast.Subscript):
        left = dotted_name(node.value)
        try:
            key = ast.literal_eval(node.slice)
            return f"{left}[{key!r}]" if left else repr(key)
        except Exception:
            return left
    return None


def tokens_from_text(text: str | None) -> set[str]:
    if not text:
        return set()
    out = set()
    for tok in TOKEN_RE.findall(text):
        if tok in NOISE:
            continue
        low = tok.lower()
        if len(low) < 4:
            continue
        out.add(tok)
    return out


def relevant_token(tok: str, seed: str) -> bool:
    low = tok.lower()
    if low in NOISE:
        return False
    root_terms = (
        "skew" if "skew" in seed else "term",
        "vol",
        "iv",
        "target",
        "label",
        "forward",
        "future",
        "change",
        "delta",
        "factor",
        "score",
        "surface",
        "structure",
        "slope",
        "spread",
        "curve",
    )
    return any(x in low for x in root_terms)


def iter_files(repo: Path):
    seen = set()
    for relroot in SEARCH_ROOTS:
        root = repo / relroot
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            try:
                rel = str(p.relative_to(repo)).replace("\\", "/")
            except ValueError:
                continue
            if rel in seen:
                continue
            seen.add(rel)
            yield p, rel


def python_ast_events(repo: Path) -> list[dict[str, Any]]:
    events = []

    for p, rel in iter_files(repo):
        if p.suffix.lower() != ".py":
            continue

        text = safe_text(p)
        if text is None:
            continue

        try:
            tree = ast.parse(text, filename=str(p))
        except SyntaxError:
            continue

        lines = text.splitlines()
        parents: dict[ast.AST, ast.AST] = {}
        for parent in ast.walk(tree):
            for child in ast.iter_child_nodes(parent):
                parents[child] = parent

        def scope_of(node: ast.AST) -> tuple[str | None, str | None]:
            func = None
            cls = None
            cur = parents.get(node)
            while cur is not None:
                if func is None and isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    func = cur.name
                if cls is None and isinstance(cur, ast.ClassDef):
                    cls = cur.name
                cur = parents.get(cur)
            return cls, func

        for node in ast.walk(tree):
            kind = None
            lhs = None
            rhs = None
            keys = []
            values = []

            if isinstance(node, ast.Assign):
                kind = "assign"
                lhs = ", ".join(expr_text(t) or "?" for t in node.targets)
                rhs = expr_text(node.value)
            elif isinstance(node, ast.AnnAssign):
                kind = "annassign"
                lhs = expr_text(node.target)
                rhs = expr_text(node.value)
            elif isinstance(node, ast.NamedExpr):
                kind = "namedexpr"
                lhs = expr_text(node.target)
                rhs = expr_text(node.value)
            elif isinstance(node, ast.keyword):
                kind = "keyword"
                lhs = node.arg
                rhs = expr_text(node.value)
            elif isinstance(node, ast.Dict):
                kind = "dict_literal"
                for k, v in zip(node.keys, node.values):
                    try:
                        kval = ast.literal_eval(k) if k is not None else None
                    except Exception:
                        kval = expr_text(k)
                    keys.append(kval)
                    values.append(expr_text(v))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                kind = "function_def"
                lhs = node.name
                rhs = None
            else:
                continue

            cls, func = scope_of(node)
            lineno = getattr(node, "lineno", 0)

            event = {
                "relative": rel,
                "line_number": lineno,
                "kind": kind,
                "class": cls,
                "function": func,
                "lhs": lhs,
                "rhs": rhs,
                "dict_keys": keys,
                "dict_values": values,
                "context": context(lines, lineno, 4) if lineno else [],
            }
            blob = " ".join(
                str(x) for x in (
                    lhs, rhs, " ".join(str(k) for k in keys),
                    " ".join(str(v) for v in values)
                )
                if x
            )
            event["tokens"] = sorted(tokens_from_text(blob))
            events.append(event)

    return events


def find_ast_events(events: list[dict[str, Any]], term: str) -> list[dict[str, Any]]:
    low = term.lower()
    hits = []
    for ev in events:
        blob = " ".join(
            str(x) for x in (
                ev.get("lhs"),
                ev.get("rhs"),
                ev.get("dict_keys"),
                ev.get("dict_values"),
                ev.get("context"),
            )
            if x is not None
        ).lower()
        if low in blob:
            hits.append(ev)
            if len(hits) >= MAX_AST_EVENTS_PER_TERM:
                break
    return hits


def text_hits(repo: Path, term: str) -> list[dict[str, Any]]:
    hits = []
    low = term.lower()

    for p, rel in iter_files(repo):
        if p.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text = safe_text(p)
        if text is None:
            continue

        lines = text.splitlines()
        for idx, line in enumerate(lines, 1):
            if low not in line.lower():
                continue
            hits.append({
                "relative": rel,
                "line_number": idx,
                "context": context(lines, idx, 5),
            })
            if len(hits) >= MAX_TEXT_CONTEXTS_PER_TERM:
                return hits

    return hits


def recursive_json_hits(obj: Any, term: str, *, path: str = "$") -> list[dict[str, Any]]:
    hits = []
    low = term.lower()

    def rec(x: Any, pth: str, parent: Any):
        if len(hits) >= MAX_JSON_HITS_PER_TERM:
            return

        if isinstance(x, dict):
            for k, v in x.items():
                kp = f"{pth}.{k}"
                if low in str(k).lower():
                    hits.append({
                        "path": kp,
                        "matched": "key",
                        "value": v if isinstance(v, (str, int, float, bool, type(None))) else None,
                        "parent_excerpt": {
                            str(pk): pv
                            for pk, pv in list(x.items())[:20]
                            if isinstance(pv, (str, int, float, bool, type(None), list))
                        },
                    })
                if isinstance(v, str) and low in v.lower():
                    hits.append({
                        "path": kp,
                        "matched": "value",
                        "value": v,
                        "parent_excerpt": {
                            str(pk): pv
                            for pk, pv in list(x.items())[:20]
                            if isinstance(pv, (str, int, float, bool, type(None), list))
                        },
                    })
                rec(v, kp, x)
        elif isinstance(x, list):
            for i, v in enumerate(x[:5000]):
                rec(v, f"{pth}[{i}]", x)

    rec(obj, path, None)
    return hits


def json_file_hits(repo: Path, term: str) -> list[dict[str, Any]]:
    all_hits = []
    for p, rel in iter_files(repo):
        if p.suffix.lower() != ".json":
            continue
        text = safe_text(p)
        if text is None or term.lower() not in text.lower():
            continue
        try:
            obj = json.loads(text)
        except Exception:
            continue
        for hit in recursive_json_hits(obj, term):
            hit["relative"] = rel
            all_hits.append(hit)
            if len(all_hits) >= MAX_JSON_HITS_PER_TERM:
                return all_hits
    return all_hits


def bfs_lineage(
    seed: str,
    ast_events: list[dict[str, Any]],
) -> dict[str, Any]:
    queue = deque([(seed, 0)])
    seen = {seed.lower()}
    nodes = []
    edges = []

    while queue and len(nodes) < MAX_BFS_TERMS:
        term, depth = queue.popleft()
        hits = find_ast_events(ast_events, term)
        nodes.append({
            "term": term,
            "depth": depth,
            "event_count": len(hits),
        })

        if depth >= MAX_BFS_DEPTH:
            continue

        candidates = Counter()
        for ev in hits:
            blob = " ".join(
                str(x) for x in (
                    ev.get("lhs"),
                    ev.get("rhs"),
                    ev.get("dict_keys"),
                    ev.get("dict_values"),
                )
                if x
            )
            for tok in tokens_from_text(blob):
                if tok.lower() == term.lower():
                    continue
                if relevant_token(tok, seed):
                    candidates[tok] += 1

        for tok, count in candidates.most_common(15):
            low = tok.lower()
            if low in seen:
                continue
            seen.add(low)
            edges.append({
                "from": term,
                "to": tok,
                "evidence_event_count": count,
                "depth": depth + 1,
            })
            queue.append((tok, depth + 1))

    return {
        "seed": seed,
        "nodes": nodes,
        "edges": edges,
    }


def semantic_marker_contexts(repo: Path, field: str) -> list[dict[str, Any]]:
    hits = text_hits(repo, field)
    scored = []

    for hit in hits:
        txt = "\n".join(hit["context"]).lower()
        markers = [m for m in SEMANTIC_MARKERS if m in txt]
        if markers:
            scored.append({
                **hit,
                "semantic_markers": markers,
                "score": len(markers),
            })

    scored.sort(key=lambda x: (-x["score"], x["relative"], x["line_number"]))
    return scored[:40]


def artifact_inventory(repo: Path) -> list[dict[str, Any]]:
    roots = [
        repo / "artifacts/current_run/02_forecast",
        repo / "src/signalforge/engines/forecasting",
    ]
    rows = []
    seen = set()

    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            try:
                rel = str(p.relative_to(repo)).replace("\\", "/")
            except ValueError:
                continue
            if rel in seen:
                continue
            seen.add(rel)

            low = p.name.lower()
            if not any(x in low for x in ("148", "forecast", "calibr", "target", "model", "label")):
                continue

            rows.append({
                "relative": rel,
                "suffix": p.suffix.lower(),
                "size_bytes": p.stat().st_size,
                "potential_serialized_model": p.suffix.lower() in {".pkl", ".pickle", ".joblib", ".bin"},
                "deserialized": False,
            })

    rows.sort(key=lambda x: x["relative"])
    return rows


def inspect_current_snapshot(path: Path) -> dict[str, Any]:
    rows = read_jsonl(path, limit=3)
    return {
        "sample_row_count": len(rows),
        "sample_rows": rows,
    }


def classify_from_evidence(seed: str, evidence: dict[str, Any]) -> dict[str, Any]:
    """
    Conservative classifier for whether exact target lineage is recovered.

    A strong direct mapping requires at least one AST event where the exact
    output seed appears on a keyword/LHS/dict key AND the RHS/value contains a
    distinct semantically meaningful identifier that can itself be found in
    another AST event.

    This authorizes lineage recovery, not surface binding semantics.
    """
    seed_hits = evidence["seed_ast_events"]
    bfs = evidence["lineage_graph"]

    direct_candidates = Counter()
    direct_examples = []

    for ev in seed_hits:
        lhs_blob = " ".join(
            str(x) for x in (ev.get("lhs"), ev.get("dict_keys"))
            if x
        ).lower()

        if seed.lower() not in lhs_blob:
            # Keyword arg name is in lhs for keyword events.
            continue

        rhs_blob = " ".join(
            str(x) for x in (ev.get("rhs"), ev.get("dict_values"))
            if x
        )
        for tok in tokens_from_text(rhs_blob):
            if tok.lower() == seed.lower():
                continue
            if relevant_token(tok, seed):
                direct_candidates[tok] += 1
                if len(direct_examples) < 20:
                    direct_examples.append({
                        "candidate": tok,
                        "event": ev,
                    })

    graph_terms = {
        n["term"].lower(): n["event_count"]
        for n in bfs["nodes"]
    }

    supported = [
        (tok, cnt, graph_terms.get(tok.lower(), 0))
        for tok, cnt in direct_candidates.items()
        if graph_terms.get(tok.lower(), 0) > 0
    ]
    supported.sort(key=lambda x: (-x[1], -x[2], x[0]))

    if supported:
        status = "direct_output_to_upstream_identifier_lineage_recovered"
    elif seed_hits:
        status = "output_field_usage_recovered_but_upstream_target_definition_not_direct"
    else:
        status = "output_field_lineage_not_recovered"

    return {
        "field": seed,
        "status": status,
        "direct_candidate_identifiers": [
            {
                "identifier": tok,
                "direct_reference_count": direct_count,
                "graph_event_count": graph_count,
            }
            for tok, direct_count, graph_count in supported[:20]
        ],
        "direct_examples": direct_examples,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    required = {
        "v142": repo / V142_SUMMARY_REL,
        "v134": repo / V134_SUMMARY_REL,
        "forecast": repo / FORECAST_ROWS_REL,
        "status": repo / WORKFLOW_STATUS_REL,
    }
    for label, p in required.items():
        if not p.is_file():
            raise RuntimeError(f"missing {label}: {p}")

    v142 = read_json(required["v142"])
    if v142.get("decision") != "SURFACE_BINDING_PRODUCER_SEMANTICS_NOT_YET_PROVEN":
        raise RuntimeError("v1.0.142 did not establish unresolved surface semantics")

    if read_json(required["v134"]).get("decision") != "PRODUCER_NATIVE_FORECAST_SEMANTIC_CONTRACT_PROVEN":
        raise RuntimeError("v1.0.134 Forecast semantic contract not accepted")

    status = read_json(required["status"])
    if status.get("active_next_stage_id") != "04j_structure_valuation":
        raise RuntimeError("workflow/current active stage is not 04j")
    if status.get("active_next_substage_id") != "04j_surface_binding":
        raise RuntimeError("workflow/current active substage is not 04j_surface_binding")

    free_gib = shutil.disk_usage(repo).free / (1024 ** 3)
    if free_gib - DISK_RESERVE_GIB < DISK_FLOOR_GIB:
        raise RuntimeError("disk safety floor failed")

    print("--- frozen v1.4.8 skew / term target-lineage trace v1.0.143 ---")
    print(f"decision date:               {DAY}")
    print("active stage:                04j_structure_valuation / 04j_surface_binding")
    print("Forecast mutation:           NONE")
    print("surface binding applied:     NO")
    print("serialized model loading:    PROHIBITED")
    print("candidate ranking:           NOT RUN")
    print("Execution adjustment:        NOT RUN")
    print("Strategy Family Eligibility: NOT USED")
    print()

    ast_events = python_ast_events(repo)
    print(f"AST events indexed:          {len(ast_events):,}")

    field_evidence = {}
    lineage_classification = {}

    for seed in SEEDS:
        seed_ast = find_ast_events(ast_events, seed)
        seed_text = text_hits(repo, seed)
        seed_json = json_file_hits(repo, seed)
        graph = bfs_lineage(seed, ast_events)
        marker_contexts = semantic_marker_contexts(repo, seed)

        field_evidence[seed] = {
            "seed_ast_events": seed_ast,
            "seed_text_hits": seed_text,
            "seed_json_hits": seed_json,
            "semantic_marker_contexts": marker_contexts,
            "lineage_graph": graph,
        }
        lineage_classification[seed] = classify_from_evidence(
            seed,
            field_evidence[seed],
        )

        print()
        print(f"--- {seed} direct lineage evidence ---")
        print(f"AST events:                  {len(seed_ast)}")
        for ev in seed_ast[:12]:
            print(
                f"{ev['relative']}:{ev['line_number']} "
                f"kind={ev['kind']} "
                f"lhs={ev.get('lhs')!r} rhs={ev.get('rhs')!r}"
            )
            if ev.get("dict_keys"):
                print(f"  dict keys: {ev['dict_keys']}")
                print(f"  dict vals: {ev['dict_values']}")

        print(f"JSON hits:                   {len(seed_json)}")
        for hit in seed_json[:10]:
            print(
                f"{hit['relative']} {hit['path']} "
                f"matched={hit['matched']} value={hit.get('value')!r}"
            )

        print("lineage classification:")
        print(f"  status:                    {lineage_classification[seed]['status']}")
        for c in lineage_classification[seed]["direct_candidate_identifiers"][:10]:
            print(
                f"  candidate: {c['identifier']} "
                f"direct={c['direct_reference_count']} "
                f"graph_events={c['graph_event_count']}"
            )

        print("top semantic contexts:")
        for hit in marker_contexts[:8]:
            print(
                f"  {hit['relative']}:{hit['line_number']} "
                f"markers={hit['semantic_markers']}"
            )
            for line in hit["context"]:
                print(f"    {line}")

    inventory = artifact_inventory(repo)
    snapshot = inspect_current_snapshot(required["forecast"])

    # Gather terms that look like explicit targets/labels from the graph and
    # direct candidates. This is for human reconciliation on the next turn.
    target_like_terms = {}
    for seed in SEEDS:
        candidates = []
        for node in field_evidence[seed]["lineage_graph"]["nodes"]:
            term = node["term"]
            low = term.lower()
            if any(
                marker in low
                for marker in (
                    "target", "label", "forward", "future", "change",
                    "delta", "factor", "score", "skew", "term", "surface",
                    "slope", "spread",
                )
            ):
                candidates.append(node)
        target_like_terms[seed] = candidates[:40]

    # We do not claim exact semantics simply from a recovered identifier.
    both_direct = all(
        lineage_classification[f]["status"]
        == "direct_output_to_upstream_identifier_lineage_recovered"
        for f in SEEDS
    )

    if both_direct:
        decision = "SURFACE_FORECAST_OUTPUT_LINEAGE_RECOVERED_TARGET_SEMANTICS_STILL_REQUIRE_INTERPRETATION"
        next_gate = "INTERPRET_RECOVERED_SKEW_TERM_TARGET_LINEAGE"
    else:
        decision = "SURFACE_FORECAST_TARGET_LINEAGE_REMAINS_INCOMPLETE"
        next_gate = "TRACE_CALIBRATION_TARGET_METADATA_AND_LABEL_BUILDERS"

    warnings = []
    if any(x["potential_serialized_model"] for x in inventory):
        warnings.append(
            "serialized_forecast_model_artifacts_inventoried_but_not_deserialized"
        )

    out_dir = repo / OUT_DIR_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    evidence_path = out_dir / "surface_target_lineage_evidence_v1143.json"
    evidence_path.write_text(
        json.dumps(
            {
                "field_evidence": field_evidence,
                "lineage_classification": lineage_classification,
                "target_like_terms": target_like_terms,
            },
            indent=2,
            sort_keys=True,
            default=str,
        ) + "\n",
        encoding="utf-8",
    )

    inventory_path = out_dir / "forecast_v148_lineage_artifact_inventory_v1143.json"
    inventory_path.write_text(
        json.dumps(inventory, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    snapshot_path = out_dir / "forecast_v148_current_snapshot_sample_v1143.json"
    snapshot_path.write_text(
        json.dumps(snapshot, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    contract = {
        "artifact_type": "signalforge_surface_forecast_target_lineage_trace",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "fields": lineage_classification,
        "target_like_terms": target_like_terms,
        "serialized_model_policy": {
            "inventoried": True,
            "deserialized": False,
            "reason": "static provenance trace only",
        },
        "authorization": {
            "contract_level_surface_binding_applied": False,
            "v1141_metrics_rank_ready": False,
            "candidate_retention_run": False,
            "execution_adjustment_applied": False,
            "historical_expectancy_filter_applied": False,
            "strategy_family_eligibility_used": False,
        },
        "decision": decision,
        "next_gate": next_gate,
    }
    contract_path = out_dir / "surface_target_lineage_contract_v1143.json"
    contract_path.write_text(
        json.dumps(contract, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    summary = {
        "artifact_type": "signalforge_surface_forecast_target_lineage_trace_summary",
        "runtime_version": VERSION,
        "decision_date": DAY,
        "is_ready": True,
        "decision": decision,
        "skew_lineage_status": lineage_classification["skew_forecast"]["status"],
        "term_lineage_status": lineage_classification["term_structure_forecast"]["status"],
        "surface_binding_authorized": False,
        "warning_count": len(warnings),
        "warnings": warnings,
        "blocker_count": 0,
        "blockers": [],
        "next_gate": next_gate,
        "evidence": str(evidence_path),
        "artifact_inventory": str(inventory_path),
        "snapshot_sample": str(snapshot_path),
        "contract": str(contract_path),
    }

    summary_path = out_dir / "surface_target_lineage_trace_summary_v1143.json"
    summary_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )

    print()
    print("--- target-lineage compact ---")
    print(f"skew lineage:                 {summary['skew_lineage_status']}")
    print(f"term lineage:                 {summary['term_lineage_status']}")
    print("surface binding authorized:   False")
    print("v1.0.141 metrics rank-ready:  False")
    print()
    print("--- compact result ---")
    print("is_ready:                     True")
    print(f"decision:                     {decision}")
    print(f"warning_count:                {len(warnings)}")
    for w in warnings:
        print(f"  WARNING: {w}")
    print("blocker_count:                 0")
    print(f"next_gate:                     {next_gate}")
    print(f"evidence:                      {evidence_path}")
    print(f"artifact inventory:            {inventory_path}")
    print(f"snapshot sample:               {snapshot_path}")
    print(f"contract:                      {contract_path}")
    print(f"summary:                       {summary_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
