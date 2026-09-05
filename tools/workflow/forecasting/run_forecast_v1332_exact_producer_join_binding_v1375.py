
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.375"

PRODUCER_REL = Path(
    "tools/workflow/forecasting/"
    "run_physical_forecast_calibration_panel_binding_v1332.py"
)

V1332_PANEL_REL = Path(
    "artifacts/current_run/"
    "04_physical_forecast_calibration_panel_binding_v1332/"
    "physical_forecast_calibration_panel_v1332.jsonl"
)

V1374_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_producer_storage_schema_binding_v1374/"
    "forecast_v1332_producer_storage_schema_binding_v1374.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1332_exact_producer_join_binding_v1375"
)

DATE_RE = re.compile(r"20\d{2}-\d{2}-\d{2}")

KEY_TERMS = (
    "symbol",
    "decision_date",
    "horizon",
    "target_realization_date",
    "target_name",
    "coordinate",
    "atm_iv",
    "skew_25delta",
    "term_slope",
    "forecast",
    "target",
)

JOIN_TERMS = (
    "join",
    "merge",
    "lookup",
    "key",
    "symbol",
    "decision_date",
    "horizon",
    "target_realization_date",
)

CHRONOLOGY_TERMS = (
    "target_realization_date",
    "decision_date",
    "chronology",
    "leak",
    "<",
)

IO_TERMS = (
    "open(",
    "read_",
    "write",
    "jsonl",
    "physical_forecast_calibration_panel_v1332",
    "historical",
    "forecast",
    "target",
)

MAX_SOURCE_HITS = 200


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, obj: Any) -> None:
    path.write_text(
        json.dumps(obj, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def source_hits(source: str, terms: tuple[str, ...]) -> list[dict[str, Any]]:
    out = []
    for no, line in enumerate(source.splitlines(), 1):
        low = line.lower()
        if any(term.lower() in low for term in terms):
            out.append({"line": no, "text": line.rstrip()})
            if len(out) >= MAX_SOURCE_HITS:
                break
    return out


def function_inventory(tree: ast.AST) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = [a.arg for a in node.args.args]
            out.append(
                {
                    "name": node.name,
                    "line": node.lineno,
                    "end_line": getattr(node, "end_lineno", None),
                    "args": args,
                }
            )
    return sorted(out, key=lambda x: x["line"])


def string_literals(tree: ast.AST) -> list[dict[str, Any]]:
    out = []
    seen = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            v = node.value
            if any(term.lower() in v.lower() for term in KEY_TERMS + ("jsonl", "v1332")):
                key = (node.lineno, v)
                if key in seen:
                    continue
                seen.add(key)
                out.append(
                    {
                        "line": node.lineno,
                        "value": v,
                    }
                )
    return sorted(out, key=lambda x: x["line"])


def dict_key_literals(tree: ast.AST) -> list[dict[str, Any]]:
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        keys = []
        for k in node.keys:
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                keys.append(k.value)
        if keys and any(k in KEY_TERMS or any(t in k for t in ("atm_iv", "skew", "term")) for k in keys):
            out.append(
                {
                    "line": node.lineno,
                    "end_line": getattr(node, "end_lineno", None),
                    "keys": keys,
                }
            )
    return sorted(out, key=lambda x: x["line"])


def sample_panel(path: Path) -> dict[str, Any]:
    first = []
    key_union = set()
    types: dict[str, set[str]] = {}
    date_keys: dict[str, list[str]] = {}

    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                continue

            first.append(obj)

            for k, v in obj.items():
                key_union.add(k)
                types.setdefault(k, set()).add(type(v).__name__)
                if isinstance(v, str) and DATE_RE.fullmatch(v):
                    date_keys.setdefault(k, []).append(v)

            if len(first) >= 5:
                break

    last = None
    with path.open("rb") as fh:
        fh.seek(0, 2)
        pos = fh.tell()
        buf = b""
        while pos > 0 and len(buf.splitlines()) < 20:
            step = min(65536, pos)
            pos -= step
            fh.seek(pos)
            buf = fh.read(step) + buf

        for raw in reversed(buf.splitlines()):
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw.decode("utf-8"))
            except Exception:
                continue
            if isinstance(obj, dict):
                last = obj
                break

    return {
        "key_union": sorted(key_union),
        "types": {k: sorted(v) for k, v in sorted(types.items())},
        "date_keys": {
            k: {
                "sample_values": vals[:10],
                "sample_min": min(vals),
                "sample_max": max(vals),
            }
            for k, vals in sorted(date_keys.items())
        },
        "first_records": first,
        "last_record": last,
    }


def identify_functions(source: str, functions: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    lines = source.splitlines()
    groups = {
        "likely_readers": [],
        "likely_joiners": [],
        "likely_row_builders": [],
        "likely_writers": [],
        "likely_chronology": [],
    }

    for fn in functions:
        start = fn["line"] - 1
        end = fn["end_line"] if fn["end_line"] else min(len(lines), start + 200)
        body = "\n".join(lines[start:end]).lower()
        rec = dict(fn)

        if any(tok in body for tok in ("read_jsonl", "json.loads", ".open(", "read_text")):
            groups["likely_readers"].append(rec)

        if any(tok in body for tok in ("lookup", "join", "merge", "target_key", "forecast_key")):
            groups["likely_joiners"].append(rec)

        if "yield {" in body or "rows.append({" in body or "row = {" in body or "out = {" in body:
            groups["likely_row_builders"].append(rec)

        if any(tok in body for tok in ("write_jsonl", ".write(", "json.dumps")):
            groups["likely_writers"].append(rec)

        if "target_realization_date" in body and "decision_date" in body:
            groups["likely_chronology"].append(rec)

    return groups


def exact_lines_around(source: str, line_numbers: set[int], radius: int = 4) -> list[dict[str, Any]]:
    lines = source.splitlines()
    wanted = set()

    for no in line_numbers:
        for i in range(max(1, no - radius), min(len(lines), no + radius) + 1):
            wanted.add(i)

    out = []
    for i in sorted(wanted):
        out.append({"line": i, "text": lines[i - 1]})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    producer = repo / PRODUCER_REL
    panel = repo / V1332_PANEL_REL
    v1374_path = repo / V1374_REL

    for label, path in (
        ("v1332 producer", producer),
        ("v1332 panel", panel),
        ("v1374 evidence", v1374_path),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1374 = read_json(v1374_path)

    if v1374.get("is_ready") is not True:
        raise RuntimeError("v1374 is not ready")

    if v1374.get("next_gate") != "NARROW_EXACT_V1332_PRODUCER_AND_JOIN_SCHEMA_BINDING":
        raise RuntimeError(
            f"v1374 next_gate unexpected: {v1374.get('next_gate')!r}"
        )

    source = producer.read_text(encoding="utf-8-sig", errors="replace")
    tree = ast.parse(source)

    funcs = function_inventory(tree)
    grouped = identify_functions(source, funcs)

    join_hits = source_hits(source, JOIN_TERMS)
    chronology_hits = source_hits(source, CHRONOLOGY_TERMS)
    io_hits = source_hits(source, IO_TERMS)
    literals = string_literals(tree)
    dicts = dict_key_literals(tree)
    panel_sample = sample_panel(panel)

    # Derive exact producer identity from filename plus output path reference.
    producer_output_reference = any(
        "physical_forecast_calibration_panel_v1332" in h["text"]
        for h in io_hits
    )

    # Candidate join schema from actual panel + source occurrences.
    panel_keys = set(panel_sample["key_union"])
    likely_join_keys = [
        k for k in ("symbol", "decision_date", "horizon")
        if k in panel_keys
    ]
    chronology_fields = [
        k for k in ("decision_date", "target_realization_date")
        if k in panel_keys
    ]

    # Collect focused source context around lines mentioning all three join keys.
    key_line_numbers = set()
    for h in join_hits:
        txt = h["text"]
        if any(k in txt for k in ("symbol", "decision_date", "horizon", "target_realization_date")):
            key_line_numbers.add(h["line"])

    focused_context = exact_lines_around(source, key_line_numbers, radius=3)

    blockers = []

    if producer.name != "run_physical_forecast_calibration_panel_binding_v1332.py":
        blockers.append("producer_filename_mismatch")

    if not producer_output_reference:
        blockers.append("producer_does_not_reference_v1332_output")

    if likely_join_keys != ["symbol", "decision_date", "horizon"]:
        blockers.append("panel_join_key_schema_not_symbol_decision_date_horizon")

    if chronology_fields != ["decision_date", "target_realization_date"]:
        blockers.append("panel_chronology_fields_missing")

    if not grouped["likely_row_builders"]:
        blockers.append("no_row_builder_function_detected")

    if not grouped["likely_writers"]:
        blockers.append("no_writer_function_detected")

    if not grouped["likely_chronology"]:
        blockers.append("no_function_referencing_decision_and_target_realization_dates")

    ready = not blockers

    result = {
        "artifact_type": "signalforge_forecast_v1332_exact_producer_join_binding",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V1332_EXACT_PRODUCER_JOIN_AND_CHRONOLOGY_BOUND"
            if ready
            else "V1332_EXACT_PRODUCER_JOIN_BINDING_BLOCKED"
        ),
        "producer": str(producer),
        "producer_sha256": sha256_file(producer),
        "producer_output_reference_proven": producer_output_reference,
        "panel": str(panel),
        "panel_size_bytes": panel.stat().st_size,
        "panel_schema_sample": panel_sample,
        "function_inventory": funcs,
        "function_role_candidates": grouped,
        "source_join_hits": join_hits,
        "source_chronology_hits": chronology_hits,
        "source_io_hits": io_hits,
        "source_string_literals": literals,
        "source_dict_key_literals": dicts,
        "focused_join_chronology_context": focused_context,
        "exact_join_key_contract": likely_join_keys,
        "chronology_field_contract": chronology_fields,
        "sidecar_required_scope_delta_count": 31,
        "sidecar_old_panel_mutation_authorized": False,
        "full_v1332_rebuild_authorized": False,
        "old_v1334_interpretation_authorized": False,
        "historical_forecast_replay_required": False,
        "canonical_mutation": False,
        "workflow_mutation": False,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "BUILD_31_DATE_ADDITIVE_CALIBRATION_PANEL_SIDECAR_FROM_EXACT_V1332_PRODUCER"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1375_BLOCKERS"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = out_dir / "forecast_v1332_exact_producer_join_binding_v1375.json"
    write_json(out_path, result)

    print("--- Forecast v1332 exact producer/join binding v1.0.375 ---")
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print(f"producer:                         {producer}")
    print(f"producer_sha256:                  {result['producer_sha256']}")
    print(f"producer_output_reference:        {producer_output_reference}")
    print(f"exact_join_key_contract:          {likely_join_keys}")
    print(f"chronology_field_contract:        {chronology_fields}")
    print(f"row_builder_candidates:           {[x['name'] for x in grouped['likely_row_builders']]}")
    print(f"writer_candidates:                {[x['name'] for x in grouped['likely_writers']]}")
    print(f"chronology_function_candidates:   {[x['name'] for x in grouped['likely_chronology']]}")
    print(f"sidecar_scope_delta_count:        31")
    print(f"old_panel_mutation:               NOT_AUTHORIZED")
    print(f"full_v1332_rebuild:               NOT_AUTHORIZED")
    print(f"old_v1334_interpretation:         NOT_AUTHORIZED")
    print(f"historical_forecast_replay:       False")
    print(f"workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {out_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
