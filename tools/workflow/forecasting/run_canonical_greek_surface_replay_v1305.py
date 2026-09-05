from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

VERSION = "1.0.305"
V1304_REL = Path("artifacts/current_run/04_canonical_surface_minimum_replay_scope_binding_v1304/canonical_surface_minimum_replay_scope_binding_v1304.json")
V1301_REL = Path("artifacts/current_run/04_v1291_surface_schema_provenance_trace_v1301/v1291_surface_schema_provenance_trace_v1301.json")
OUT_DIR_NAME = "04_canonical_Greek_only_quarter_native_full_surface_targets_v1305"
HORIZONS = (5, 10, 20, 40, 60)
COORDS = ("atm_iv_30d", "skew_25delta", "atm_term_slope")
HARD_FLOOR_GIB = 70.0
RESERVE_GIB = 5.0


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            block = fh.read(1024 * 1024)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def free_gib(path: Path) -> float:
    return shutil.disk_usage(path).free / (1024 ** 3)


def choose_v1291_runner(provenance: dict[str, Any]) -> Path:
    candidates = []
    for raw in provenance.get("v1291_runner_candidates", []):
        path = Path(raw)
        if path.is_file():
            candidates.append(path.resolve())

    ranked = []
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8-sig", errors="ignore")
        except Exception:
            continue
        low = (path.name + "\n" + text[:10000]).lower()
        score = 0
        score += 10 if "1291" in path.name.lower() else 0
        score += 8 if "1.0.291" in low else 0
        score += 4 if ("greek_only" in low or "greek-only" in low) else 0
        score += 4 if ("quarter_native" in low or "quarter-native" in low) else 0
        score += 5 if "surface_from_rows" in text else 0
        score += 5 if "build_forward_targets" in text else 0
        score += 8 if "historical_physical_surface_panel_v1291" in text else 0
        ranked.append((score, path))

    ranked.sort(key=lambda x: (-x[0], str(x[1]).lower()))
    if not ranked or ranked[0][0] < 10:
        raise RuntimeError(f"could not source-bind accepted v1291 full replay runner; candidates={candidates}")

    top_score = ranked[0][0]
    tied = [path for score, path in ranked if score == top_score]
    if len(tied) > 1:
        hashes = {sha256_file(path) for path in tied}
        if len(hashes) != 1:
            raise RuntimeError("ambiguous v1291 runner binding: " + ", ".join(str(path) for path in tied))
    return ranked[0][1]


def canonical_owner_path(scope: dict[str, Any]) -> Path:
    owner = scope.get("canonical_surface_owner")
    if not isinstance(owner, dict):
        raise RuntimeError("v1304 evidence lacks canonical_surface_owner")
    raw = owner.get("path")
    if not raw:
        raise RuntimeError("v1304 canonical_surface_owner lacks path")
    path = Path(raw).resolve()
    if not path.is_file():
        raise RuntimeError(f"canonical surface owner source missing: {path}")
    return path


class SurfaceCallTransformer(ast.NodeTransformer):
    def __init__(self):
        self.replaced_calls = 0

    def visit_Call(self, node: ast.Call):
        self.generic_visit(node)
        matched = False
        if isinstance(node.func, ast.Name):
            matched = node.func.id == "surface_from_rows"
        elif isinstance(node.func, ast.Attribute):
            matched = node.func.attr == "surface_from_rows"
        if matched:
            node.func = ast.Name(id="_sf_canonical_surface_from_rows", ctx=ast.Load())
            self.replaced_calls += 1
        return node


def patch_v1291_runner(source: Path, generated: Path, owner: Path) -> dict[str, Any]:
    text = source.read_text(encoding="utf-8-sig", errors="strict")
    tree = ast.parse(text, filename=str(source))
    transformer = SurfaceCallTransformer()
    tree = transformer.visit(tree)
    ast.fix_missing_locations(tree)
    if transformer.replaced_calls <= 0:
        raise RuntimeError("accepted v1291 runner has no surface_from_rows call to replace")

    injection_text = """
import importlib.util as _sf_importlib_util
import sys as _sf_sys
from pathlib import Path as _sf_Path

_sf_canonical_owner_path = _sf_Path(__OWNER_PATH__)
_sf_canonical_spec = _sf_importlib_util.spec_from_file_location(
    "sf_canonical_surface_owner_v1305",
    _sf_canonical_owner_path,
)
if _sf_canonical_spec is None or _sf_canonical_spec.loader is None:
    raise RuntimeError(
        f"cannot load canonical surface owner: {_sf_canonical_owner_path}"
    )
_sf_canonical_module = _sf_importlib_util.module_from_spec(_sf_canonical_spec)
_sf_sys.modules["sf_canonical_surface_owner_v1305"] = _sf_canonical_module
_sf_canonical_spec.loader.exec_module(_sf_canonical_module)
_sf_canonical_surface_from_rows = getattr(
    _sf_canonical_module,
    "surface_from_rows",
    None,
)
if not callable(_sf_canonical_surface_from_rows):
    raise RuntimeError("canonical surface owner lacks callable surface_from_rows")
""".replace("__OWNER_PATH__", repr(str(owner)))

    injection = ast.parse(injection_text).body
    idx = 0
    while idx < len(tree.body) and isinstance(tree.body[idx], ast.ImportFrom) and tree.body[idx].module == "__future__":
        idx += 1
    tree.body[idx:idx] = injection
    patched = ast.unparse(tree) + "\n"

    replacements = {
        "04_Greek_only_quarter_native_full_surface_targets_v1291": OUT_DIR_NAME,
        "historical_physical_surface_panel_v1291.jsonl": "historical_physical_surface_panel_v1305.jsonl",
        "historical_physical_surface_forward_targets_v1291.jsonl": "historical_physical_surface_forward_targets_v1305.jsonl",
        "Greek_only_quarter_native_full_surface_target_rebuild_summary_v1291.json": "canonical_Greek_only_quarter_native_full_surface_target_rebuild_summary_v1305.json",
        "Greek_only_quarter_native_full_surface_target_rebuild_evidence_v1291.json": "canonical_Greek_only_quarter_native_full_surface_target_rebuild_evidence_v1305.json",
        "v1.0.291": "v1.0.305",
        "1.0.291": "1.0.305",
    }
    for old, new in replacements.items():
        patched = patched.replace(old, new)

    compile(patched, str(generated), "exec")
    generated.parent.mkdir(parents=True, exist_ok=True)
    generated.write_text(patched, encoding="utf-8", newline="\n")

    return {
        "source_runner": str(source),
        "source_sha256": sha256_file(source),
        "generated_runner": str(generated),
        "generated_sha256": sha256_file(generated),
        "canonical_surface_owner": str(owner),
        "canonical_surface_owner_sha256": sha256_file(owner),
        "surface_call_replacements": transformer.replaced_calls,
        "output_namespace": OUT_DIR_NAME,
    }


def find_output_file(out_dir: Path, preferred_name: str, contains: tuple[str, ...]) -> Path:
    preferred = out_dir / preferred_name
    if preferred.is_file():
        return preferred
    candidates = []
    for path in out_dir.rglob("*.jsonl"):
        low = path.name.lower()
        if all(token in low for token in contains):
            candidates.append(path)
    if len(candidates) == 1:
        return candidates[0]
    raise RuntimeError(f"could not uniquely bind output {preferred_name}; candidates={candidates}")


def validate_outputs(repo: Path, patch_evidence: dict[str, Any]) -> dict[str, Any]:
    import math
    out_dir = repo / "artifacts/current_run" / OUT_DIR_NAME
    if not out_dir.is_dir():
        raise RuntimeError(f"v1305 output directory missing: {out_dir}")

    panel = find_output_file(out_dir, "historical_physical_surface_panel_v1305.jsonl", ("surface", "panel"))
    targets = find_output_file(out_dir, "historical_physical_surface_forward_targets_v1305.jsonl", ("surface", "forward", "target"))

    def finite(value):
        try:
            return math.isfinite(float(value))
        except Exception:
            return False

    panel_rows = 0
    panel_symbols = set()
    panel_dates = set()
    coord_present = {coord: 0 for coord in COORDS}
    coord_finite = {coord: 0 for coord in COORDS}
    july10 = 0
    aug27 = 0

    with panel.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            if not isinstance(row, dict):
                continue
            panel_rows += 1
            symbol = str(row.get("symbol") or row.get("underlying_symbol") or "").strip().upper()
            day = str(row.get("quote_date") or row.get("decision_date") or row.get("observation_date") or "")[:10]
            if symbol:
                panel_symbols.add(symbol)
            if len(day) == 10:
                panel_dates.add(day)
            if day == "2026-07-10":
                july10 += 1
            if day == "2026-08-27":
                aug27 += 1
            for coord in COORDS:
                if coord in row:
                    coord_present[coord] += 1
                if finite(row.get(coord)):
                    coord_finite[coord] += 1

    target_rows = 0
    root_union = set()
    target_found = {f"{coord}|{h}": 0 for coord in COORDS for h in HORIZONS}
    finite_change = {f"{coord}|{h}": 0 for coord in COORDS for h in HORIZONS}

    with targets.open("r", encoding="utf-8-sig", errors="strict") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            row = json.loads(s)
            if not isinstance(row, dict):
                continue
            target_rows += 1
            ft = row.get("forward_targets")
            if not isinstance(ft, dict):
                continue
            root_union.update(ft.keys())
            for key in target_found:
                payload = ft.get(key)
                if not isinstance(payload, dict):
                    continue
                if payload.get("target_found") is True:
                    target_found[key] += 1
                if finite(payload.get("change")):
                    finite_change[key] += 1

    expected_keys = set(target_found)
    blockers = []
    if panel_rows != 250239:
        blockers.append(f"panel_row_count:{panel_rows}!=250239")
    if len(panel_symbols) != 193:
        blockers.append(f"panel_symbol_count:{len(panel_symbols)}!=193")
    if len(panel_dates) != 1317:
        blockers.append(f"panel_date_count:{len(panel_dates)}!=1317")
    if july10 != 193:
        blockers.append(f"july10_surface_rows:{july10}!=193")
    if aug27 != 193:
        blockers.append(f"aug27_surface_rows:{aug27}!=193")
    for coord in COORDS:
        if coord_present[coord] <= 0:
            blockers.append(f"{coord}:field_absent")
        if coord_finite[coord] <= 0:
            blockers.append(f"{coord}:zero_finite_rows")
    if target_rows != panel_rows:
        blockers.append(f"target_row_count:{target_rows}!={panel_rows}")
    if root_union != expected_keys:
        blockers.append("forward_target_root_keys_not_exact_15")
    for key in sorted(expected_keys):
        if target_found[key] <= 0:
            blockers.append(f"{key}:zero_target_found_true")
        if finite_change[key] <= 0:
            blockers.append(f"{key}:zero_finite_change")

    ready = not blockers
    return {
        "artifact_type": "signalforge_canonical_greek_surface_replay_validation",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": "CANONICAL_GREEK_ONLY_PHYSICAL_SURFACE_AND_FULL_15_KEY_TARGETS_PROVEN" if ready else "CANONICAL_GREEK_ONLY_PHYSICAL_SURFACE_REPLAY_BLOCKED",
        "panel": str(panel),
        "targets": str(targets),
        "panel_rows": panel_rows,
        "panel_symbol_count": len(panel_symbols),
        "panel_date_count": len(panel_dates),
        "panel_first_date": min(panel_dates) if panel_dates else None,
        "panel_last_date": max(panel_dates) if panel_dates else None,
        "july10_surface_rows": july10,
        "aug27_surface_rows": aug27,
        "coordinate_present_rows": coord_present,
        "coordinate_finite_rows": coord_finite,
        "target_rows": target_rows,
        "target_root_key_count": len(root_union),
        "target_root_keys": sorted(root_union),
        "nested_target_found_true": target_found,
        "nested_finite_change": finite_change,
        "quote_reread": False,
        "open_interest_reread": False,
        "forecast_replay": False,
        "patch_evidence": patch_evidence,
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": "DOCUMENT_AND_CLOSE_PHYSICAL_SURFACE_TARGET_SUBLAYER" if ready else "RECONCILE_ONLY_REPORTED_CANONICAL_SURFACE_REPLAY_BLOCKER",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()
    repo = Path(args.repo).resolve()

    scope_path = repo / V1304_REL
    provenance_path = repo / V1301_REL
    for label, path in (("v1304 replay-scope evidence", scope_path), ("v1301 provenance evidence", provenance_path)):
        if not path.is_file():
            raise RuntimeError(f"missing {label}: {path}")

    scope = read_json(scope_path)
    provenance = read_json(provenance_path)
    if scope.get("decision") != "CANONICAL_SURFACE_MINIMUM_REPLAY_SCOPE_BOUND":
        raise RuntimeError("v1304 replay-scope decision is not accepted")
    if scope.get("minimum_replay_scope") != "RERUN_CANONICAL_SURFACE_FROM_GREEK_PARTITIONS_ONLY":
        raise RuntimeError("v1304 does not authorize Greek-only canonical replay")

    free = free_gib(repo)
    if free - RESERVE_GIB < HARD_FLOOR_GIB:
        raise RuntimeError(f"disk floor preflight failed: free={free:.3f} GiB reserve={RESERVE_GIB:.1f} hard_floor={HARD_FLOOR_GIB:.1f}")

    source = choose_v1291_runner(provenance)
    owner = canonical_owner_path(scope)
    generated = repo / "tools/workflow/forecasting/run_canonical_Greek_only_quarter_native_full_surface_targets_v1305.py"
    patch_evidence = patch_v1291_runner(source, generated, owner)

    out_dir = repo / "artifacts/current_run" / OUT_DIR_NAME
    out_dir.mkdir(parents=True, exist_ok=True)
    binding_path = out_dir / "canonical_Greek_surface_replay_binding_v1305.json"
    binding_path.write_text(json.dumps({
        "artifact_type": "signalforge_canonical_greek_surface_replay_binding",
        "runtime_version": VERSION,
        "decision": "CANONICAL_GREEK_ONLY_SURFACE_REPLAY_BOUND",
        "free_disk_gib": free,
        "hard_floor_gib": HARD_FLOOR_GIB,
        "reserve_gib": RESERVE_GIB,
        "quote_reread": False,
        "open_interest_reread": False,
        "forecast_replay": False,
        **patch_evidence,
    }, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")

    print("--- canonical Greek-only physical-surface replay v1.0.305 ---")
    print(f"repository root:              {repo}")
    print(f"accepted v1291 runner:        {source}")
    print(f"canonical surface owner:      {owner}")
    print(f"generated runner:             {generated}")
    print(f"surface call replacements:    {patch_evidence['surface_call_replacements']}")
    print(f"free disk GiB:                {free:.3f}")
    print(f"hard floor GiB:               {HARD_FLOOR_GIB:.1f}")
    print(f"reserve GiB:                  {RESERVE_GIB:.1f}")
    print("Greek partition reread:       YES")
    print("quote reread:                 NO")
    print("open-interest reread:         NO")
    print("historical Forecast replay:   NO")
    print("Opportunity/Construction:     NO")
    print()

    env = os.environ.copy()
    src_root = str(repo / "src")
    env["PYTHONPATH"] = src_root if not env.get("PYTHONPATH") else src_root + os.pathsep + env["PYTHONPATH"]

    print("--- execute bound canonical replay ---")
    completed = subprocess.run([sys.executable, "-u", str(generated), "--repo", str(repo)], cwd=str(repo), env=env, check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"generated canonical Greek-only surface replay failed with exit code {completed.returncode}")

    validation = validate_outputs(repo, patch_evidence)
    validation_path = out_dir / "canonical_Greek_surface_replay_validation_v1305.json"
    validation_path.write_text(json.dumps(validation, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")

    print()
    print("--- v1305 closure compact ---")
    print(f"is_ready:                     {validation['is_ready']}")
    print(f"decision:                     {validation['decision']}")
    print(f"panel_rows:                   {validation['panel_rows']}")
    print(f"panel_symbols:                {validation['panel_symbol_count']}")
    print(f"panel_dates:                  {validation['panel_date_count']}")
    print(f"July10_surface_rows:          {validation['july10_surface_rows']}")
    print(f"Aug27_surface_rows:           {validation['aug27_surface_rows']}")
    print(f"coordinate_finite_rows:       {validation['coordinate_finite_rows']}")
    print(f"target_root_key_count:        {validation['target_root_key_count']}")
    print(f"blocker_count:                {validation['blocker_count']}")
    for blocker in validation["blockers"]:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {validation['next_gate']}")
    print(f"validation:                   {validation_path}")

    if not validation["is_ready"]:
        raise RuntimeError("canonical Greek-only physical-surface replay completed but closure validation reported blockers")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
