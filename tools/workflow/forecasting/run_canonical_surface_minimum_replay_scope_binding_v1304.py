
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.304"

V1303_REL = Path(
    "artifacts/current_run/"
    "04_v1291_surface_semantic_divergence_attribution_v1303/"
    "v1291_surface_semantic_divergence_attribution_v1303.json"
)
V1291_PANEL_REL = Path(
    "artifacts/current_run/"
    "04_Greek_only_quarter_native_full_surface_targets_v1291/"
    "historical_physical_surface_panel_v1291.jsonl"
)
OUT_REL = Path(
    "artifacts/current_run/"
    "04_canonical_surface_minimum_replay_scope_binding_v1304"
)

CANONICAL_FIELDS = ("skew_25delta", "atm_term_slope")
RAW_REQUIRED_HINTS = {
    "skew_25delta": {
        "delta",
        "implied_volatility",
        "implied_vol",
        "option_type",
        "right",
        "expiration",
        "expiration_date",
        "dte",
        "contract_id",
        "symbol",
    },
    "atm_term_slope": {
        "delta",
        "implied_volatility",
        "implied_vol",
        "option_type",
        "right",
        "expiration",
        "expiration_date",
        "dte",
        "contract_id",
        "symbol",
    },
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="ignore")


def source_segment(text: str, node: ast.AST) -> str:
    return ast.get_source_segment(text, node) or ""


def function_node(tree: ast.AST, name: str):
    for node in getattr(tree, "body", []):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    return None


def trace_function_dependencies(path: Path, fn_name: str) -> dict[str, Any] | None:
    try:
        text = read_text(path)
        tree = ast.parse(text)
    except Exception:
        return None

    fn = function_node(tree, fn_name)
    if fn is None:
        return None

    target_assignments = []
    string_literals = set()
    name_reads = set()
    dict_get_keys = set()
    subscript_keys = set()
    calls = set()

    for node in ast.walk(fn):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            string_literals.add(node.value)

        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            name_reads.add(node.id)

        if isinstance(node, ast.Call):
            try:
                calls.add(ast.unparse(node.func))
            except Exception:
                pass

            try:
                func_text = ast.unparse(node.func)
            except Exception:
                func_text = ""

            if func_text.endswith(".get") and node.args:
                a0 = node.args[0]
                if isinstance(a0, ast.Constant) and isinstance(a0.value, str):
                    dict_get_keys.add(a0.value)

        if isinstance(node, ast.Subscript):
            sl = node.slice
            if isinstance(sl, ast.Constant) and isinstance(sl.value, str):
                subscript_keys.add(sl.value)

        if isinstance(node, (ast.Assign, ast.AnnAssign, ast.Dict, ast.Return)):
            snippet = source_segment(text, node)
            low = snippet.lower()
            if any(field in low for field in CANONICAL_FIELDS):
                target_assignments.append(
                    {
                        "lineno": getattr(node, "lineno", None),
                        "type": type(node).__name__,
                        "source": snippet,
                    }
                )

    literal_field_refs = sorted(
        {
            s
            for s in string_literals | dict_get_keys | subscript_keys
            if any(
                token in s.lower()
                for token in (
                    "delta",
                    "iv",
                    "implied",
                    "expiration",
                    "dte",
                    "option",
                    "right",
                    "contract",
                    "symbol",
                    "skew",
                    "term",
                    "atm",
                )
            )
        }
    )

    return {
        "path": str(path),
        "function": fn_name,
        "function_source": source_segment(text, fn),
        "target_assignments": target_assignments[:120],
        "literal_field_refs": literal_field_refs,
        "name_reads": sorted(name_reads),
        "calls": sorted(calls),
    }


def candidate_source_paths(repo: Path, evidence: dict[str, Any]) -> list[Path]:
    out: list[Path] = []

    # Prefer exact source paths already captured by v1303.
    for rec in evidence.get("source_traces", []):
        raw = rec.get("path")
        if not raw:
            continue
        path = Path(raw)
        if path.is_file():
            out.append(path)

    # Ensure semantic-owner candidates are included even if v1303 truncated.
    for root in (repo / "tools", repo / "src"):
        if not root.exists():
            continue
        for path in root.rglob("*.py"):
            low_name = path.name.lower()
            if "1195" in low_name:
                out.append(path)
                continue

            try:
                text = read_text(path)
            except Exception:
                continue

            if "def surface_from_rows" in text:
                out.append(path)

    dedup = []
    seen = set()
    for path in out:
        key = str(path.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        dedup.append(path.resolve())
    return dedup


def discover_v1291_intermediates(repo: Path) -> list[dict[str, Any]]:
    root = repo / "artifacts/current_run"
    if not root.exists():
        return []

    records = []

    for path in root.rglob("*"):
        if not path.is_file():
            continue

        low = str(path).lower()
        if "1291" not in low:
            continue

        if path.suffix.lower() not in (".jsonl", ".json", ".ndjson", ".zst"):
            continue

        # We only need evidence of reusable intermediate granularity.
        kind = "other"
        if "checkpoint" in low:
            kind = "checkpoint"
        elif "quarter" in low:
            kind = "quarter"
        elif "surface" in low:
            kind = "surface"
        elif "greek" in low:
            kind = "greek"

        records.append(
            {
                "path": str(path),
                "kind": kind,
                "bytes": path.stat().st_size,
            }
        )

    records.sort(key=lambda r: (r["kind"], r["path"]))
    return records[:300]


def inspect_jsonl_schema(path: Path, limit: int = 200) -> dict[str, Any]:
    keys = set()
    rows = 0
    sample = None

    try:
        with path.open("r", encoding="utf-8-sig", errors="ignore") as fh:
            for line in fh:
                s = line.strip()
                if not s:
                    continue

                row = json.loads(s)
                if not isinstance(row, dict):
                    continue

                rows += 1
                keys.update(row.keys())

                if sample is None:
                    sample = {
                        k: row.get(k)
                        for k in (
                            "symbol",
                            "quote_date",
                            "decision_date",
                            "contract_id",
                            "expiration",
                            "option_type",
                            "right",
                            "delta",
                            "implied_volatility",
                            "implied_vol",
                            "dte",
                            "skew_25delta",
                            "atm_term_slope",
                            "skew_25delta_iv_30d",
                            "atm_term_slope_annualized",
                        )
                        if k in row
                    }

                if rows >= limit:
                    break
    except Exception:
        return {
            "readable_jsonl": False,
            "sample_rows": 0,
            "keys": [],
            "sample": None,
        }

    return {
        "readable_jsonl": True,
        "sample_rows": rows,
        "keys": sorted(keys),
        "sample": sample,
    }


def classify_reuse_candidate(
    schema: dict[str, Any],
    required_union: set[str],
) -> str:
    keys = set(schema.get("keys", []))

    if not keys:
        return "not_row_jsonl"

    contract_like = (
        ("delta" in keys)
        and (
            "implied_volatility" in keys
            or "implied_vol" in keys
        )
        and (
            "expiration" in keys
            or "expiration_date" in keys
        )
        and "dte" in keys
    )

    if contract_like:
        return "reusable_contract_rows_candidate"

    if {
        "atm_iv_30d",
        "skew_25delta",
        "atm_term_slope",
    }.issubset(keys):
        return "already_canonical_surface_rows"

    if "atm_iv_30d" in keys:
        return "surface_rows_without_canonical_skew_term"

    return "insufficient_for_canonical_surface_replay"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    evidence_path = repo / V1303_REL
    panel_path = repo / V1291_PANEL_REL

    for label, path in (
        ("v1303 evidence", evidence_path),
        ("v1291 panel", panel_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    evidence = read_json(evidence_path)
    source_paths = candidate_source_paths(repo, evidence)

    traces = []
    canonical_owner_candidates = []

    for path in source_paths:
        trace = trace_function_dependencies(path, "surface_from_rows")
        if trace is None:
            continue

        traces.append(trace)

        src = trace["function_source"].lower()
        if all(field in src for field in CANONICAL_FIELDS):
            canonical_owner_candidates.append(trace)

    if not canonical_owner_candidates:
        raise RuntimeError(
            "no surface_from_rows source was found that emits both "
            "canonical skew_25delta and atm_term_slope"
        )

    # Prefer historical v1195 semantic owner.
    canonical_owner_candidates.sort(
        key=lambda rec: (
            0 if "1195" in Path(rec["path"]).name.lower() else 1,
            rec["path"],
        )
    )
    owner = canonical_owner_candidates[0]

    owner_refs = set(owner.get("literal_field_refs", []))
    required_union = set()

    for field in CANONICAL_FIELDS:
        required_union |= RAW_REQUIRED_HINTS[field]

    intermediates = discover_v1291_intermediates(repo)
    inspected_intermediates = []

    for rec in intermediates:
        path = Path(rec["path"])

        if path.suffix.lower() not in (".jsonl", ".ndjson"):
            continue

        schema = inspect_jsonl_schema(path)

        inspected_intermediates.append(
            {
                **rec,
                **schema,
                "reuse_class": classify_reuse_candidate(
                    schema,
                    required_union,
                ),
            }
        )

    reusable_contract = [
        rec
        for rec in inspected_intermediates
        if rec["reuse_class"] == "reusable_contract_rows_candidate"
    ]
    already_canonical = [
        rec
        for rec in inspected_intermediates
        if rec["reuse_class"] == "already_canonical_surface_rows"
    ]

    if already_canonical:
        minimum_scope = (
            "REASSEMBLE_CANONICAL_SURFACE_FROM_EXISTING_CANONICAL_CHECKPOINTS"
        )
        requires_greek_partition_reread = False
    elif reusable_contract:
        minimum_scope = (
            "RERUN_ONLY_CANONICAL_SURFACE_FROM_ROWS_OVER_EXISTING_CONTRACT_CHECKPOINTS"
        )
        requires_greek_partition_reread = False
    else:
        minimum_scope = (
            "RERUN_CANONICAL_SURFACE_FROM_GREEK_PARTITIONS_ONLY"
        )
        requires_greek_partition_reread = True

    result = {
        "artifact_type": (
            "signalforge_canonical_surface_minimum_replay_scope_binding"
        ),
        "runtime_version": VERSION,
        "is_ready": True,
        "decision": "CANONICAL_SURFACE_MINIMUM_REPLAY_SCOPE_BOUND",
        "canonical_surface_owner": owner,
        "all_surface_from_rows_traces": traces,
        "canonical_fields": list(CANONICAL_FIELDS),
        "owner_literal_field_refs": sorted(owner_refs),
        "v1291_intermediate_file_count": len(intermediates),
        "inspected_v1291_jsonl_intermediates": inspected_intermediates,
        "reusable_contract_checkpoint_count": len(reusable_contract),
        "already_canonical_checkpoint_count": len(already_canonical),
        "reusable_contract_checkpoint_sample": reusable_contract[:20],
        "already_canonical_checkpoint_sample": already_canonical[:20],
        "minimum_replay_scope": minimum_scope,
        "requires_greek_partition_reread": requires_greek_partition_reread,
        "requires_quote_reread": False,
        "requires_open_interest_reread": False,
        "requires_surface_panel_full_rebuild": True,
        "requires_forecast_replay": False,
        "requires_target_regeneration_after_surface_repair": True,
        "stage_boundary": "FORECAST_PHYSICAL_SURFACE_SUBLAYER_ONLY",
        "next_gate": (
            "EXECUTE_BOUND_MINIMUM_CANONICAL_SURFACE_REPLAY"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = (
        out_dir
        / "canonical_surface_minimum_replay_scope_binding_v1304.json"
    )
    out_path.write_text(
        json.dumps(
            result,
            indent=2,
            sort_keys=True,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )

    print("--- canonical surface minimum replay-scope binding v1.0.304 ---")
    print(f"repository root:              {repo}")
    print("surface replay:               NO")
    print("target regeneration:          NO")
    print("Forecast replay:              NO")
    print()

    print("--- canonical semantic owner ---")
    print(f"path:                         {owner['path']}")
    print(
        f"literal field refs:           "
        f"{sorted(owner_refs)}"
    )
    print()

    print("--- v1291 reusable intermediates ---")
    print(
        f"intermediate files found:     {len(intermediates)}"
    )
    print(
        f"JSONL intermediates inspected:{len(inspected_intermediates)}"
    )
    print(
        f"contract-row candidates:      {len(reusable_contract)}"
    )
    print(
        f"canonical checkpoints:        {len(already_canonical)}"
    )
    for rec in reusable_contract[:10]:
        print(
            f"  CONTRACT: {rec['path']} keys={rec['keys']}"
        )
    for rec in already_canonical[:10]:
        print(
            f"  CANONICAL: {rec['path']} keys={rec['keys']}"
        )
    print()

    print("--- compact result ---")
    print("is_ready:                     True")
    print(
        "decision:                     "
        "CANONICAL_SURFACE_MINIMUM_REPLAY_SCOPE_BOUND"
    )
    print(
        f"minimum_replay_scope:         {minimum_scope}"
    )
    print(
        f"requires_greek_partition_reread:{requires_greek_partition_reread}"
    )
    print("requires_quote_reread:        False")
    print("requires_open_interest_reread:False")
    print("requires_forecast_replay:     False")
    print(
        "requires_target_regeneration: True"
    )
    print(
        "next_gate:                    "
        "EXECUTE_BOUND_MINIMUM_CANONICAL_SURFACE_REPLAY"
    )
    print(f"evidence:                     {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
