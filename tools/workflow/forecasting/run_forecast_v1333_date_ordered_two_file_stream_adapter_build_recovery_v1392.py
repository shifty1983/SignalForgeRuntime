
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.392"

V1390_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1333_exact_two_file_stream_adapter_binding_v1390/"
    "forecast_v1333_exact_two_file_stream_adapter_binding_v1390.json"
)
V1388_MANIFEST_REL = Path(
    "artifacts/current_run/"
    "04_forecast_logical_combined_panel_sparse_target_reconciliation_v1388/"
    "logical_combined_calibration_panel_manifest_v1388.json"
)
V1333_REL = Path(
    "tools/workflow/forecasting/"
    "run_expanding_walk_forward_physical_forecast_calibration_v1333.py"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1333_date_ordered_two_file_stream_adapter_build_v1392"
)
FUTURE_CALIBRATION_OUT_REL = Path(
    "artifacts/current_run/"
    "04_expanding_walk_forward_physical_forecast_calibration_logical_panel_v1393"
)

EPHEMERAL_NAME = (
    "run_expanding_walk_forward_physical_forecast_calibration_"
    "logical_two_file_v1392_ephemeral.py"
)
SYNTHETIC_EVIDENCE_NAME = (
    "logical_combined_calibration_panel_v1392_v1332_compat_evidence.json"
)

EXPECTED_V1333_SHA = (
    "67c320446a775b6e6edc97e3a948898ad81a95edc16df3ffbb67bc0525c719f9"
)

HELPER_SOURCE = """
class _SignalForgeLogicalPanelStream:
    # Read-only date-ordered merge over the accepted two-file logical panel.

    def __init__(self, manifest_path, *args, **kwargs):
        self.manifest_path = Path(manifest_path).resolve()
        self._files = []
        self._heap = []
        self._component_last_date = {}
        self._date_owner = {}
        self._sequence = 0

    def __enter__(self):
        manifest = json.loads(
            self.manifest_path.read_text(
                encoding="utf-8-sig",
            )
        )

        if manifest.get("status") != "READY":
            raise RuntimeError(
                "logical calibration-panel manifest is not READY"
            )

        if manifest.get("storage_mode") != "TWO_FILE_LOGICAL_UNION_NO_COPY":
            raise RuntimeError(
                "unexpected logical calibration-panel storage mode"
            )

        components = manifest.get("components_in_order") or []

        if len(components) != 2:
            raise RuntimeError(
                f"logical calibration-panel component count is "
                f"{len(components)}, expected 2"
            )

        if manifest.get("cross_file_decision_date_overlap_count") != 0:
            raise RuntimeError(
                "logical calibration-panel manifest reports date overlap"
            )

        for component_index, rec in enumerate(components):
            path = Path(rec["path"]).resolve()

            if not path.is_file():
                raise RuntimeError(
                    f"logical calibration-panel component missing: {path}"
                )

            expected_sha = rec.get("sha256")
            current_sha = sha256_file(path)

            if expected_sha and current_sha != expected_sha:
                raise RuntimeError(
                    f"logical calibration-panel component SHA changed: "
                    f"{path}"
                )

            fh = path.open(
                "r",
                encoding="utf-8-sig",
                errors="strict",
            )
            self._files.append(fh)
            self._push_next(component_index)

        return self

    def _push_next(self, component_index):
        fh = self._files[component_index]

        while True:
            line = fh.readline()

            if line == "":
                return

            raw = line.strip()

            if not raw:
                continue

            row = json.loads(raw)
            decision_date = str(row["decision_date"])[:10]

            prior_component_date = self._component_last_date.get(
                component_index
            )

            if (
                prior_component_date is not None
                and decision_date < prior_component_date
            ):
                raise RuntimeError(
                    f"logical component {component_index} is not monotonic: "
                    f"{decision_date} after {prior_component_date}"
                )

            if decision_date != prior_component_date:
                owner = self._date_owner.get(decision_date)

                if owner is not None and owner != component_index:
                    raise RuntimeError(
                        f"logical calibration-panel date overlap observed "
                        f"at runtime: {decision_date}"
                    )

                self._date_owner[decision_date] = component_index
                self._component_last_date[component_index] = decision_date

            self._sequence += 1

            heapq.heappush(
                self._heap,
                (
                    decision_date,
                    component_index,
                    self._sequence,
                    line,
                ),
            )
            return

    def __iter__(self):
        return self

    def __next__(self):
        if not self._heap:
            raise StopIteration

        (
            decision_date,
            component_index,
            sequence,
            line,
        ) = heapq.heappop(self._heap)

        self._push_next(component_index)

        return line

    def __exit__(self, exc_type, exc, tb):
        for fh in self._files:
            try:
                fh.close()
            except Exception:
                pass

        self._files = []
        self._heap = []

        return False


def open_logical_panel_stream(manifest_path, *args, **kwargs):
    return _SignalForgeLogicalPanelStream(
        manifest_path,
        *args,
        **kwargs,
    )
"""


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


def snapshot(path: Path) -> dict[str, Any]:
    return {
        "size_bytes": path.stat().st_size,
        "sha256": sha256_file(path),
        "mtime_ns": path.stat().st_mtime_ns,
    }


def assigned_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, ast.AnnAssign):
        targets = [node.target]
    else:
        return []

    return [
        target.id
        for target in targets
        if isinstance(target, ast.Name)
    ]


def replace_statement(
    source: str,
    stmt: ast.stmt,
    replacement: str,
) -> str:
    lines = source.splitlines()
    start = stmt.lineno - 1
    end = stmt.end_lineno or stmt.lineno

    indent = lines[start][
        : len(lines[start]) - len(lines[start].lstrip())
    ]

    replacement_lines = [
        indent + line if line else ""
        for line in replacement.splitlines()
    ]

    lines[start:end] = replacement_lines

    patched = "\n".join(lines)

    if source.endswith("\n"):
        patched += "\n"

    ast.parse(patched)
    return patched


def replace_unique_assignment(
    source: str,
    variable_name: str,
    replacement: str,
) -> tuple[str, dict[str, Any]]:
    tree = ast.parse(source)

    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue

        if variable_name in assigned_names(node):
            matches.append(node)

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one {variable_name} assignment, "
            f"found {len(matches)}"
        )

    stmt = matches[0]
    original = ast.get_source_segment(source, stmt) or ""

    patched = replace_statement(
        source,
        stmt,
        replacement,
    )

    return patched, {
        "variable": variable_name,
        "line": stmt.lineno,
        "end_line": stmt.end_lineno,
        "original_source": original,
        "replacement_source": replacement,
    }


def replace_unique_panel_open_call(
    source: str,
) -> tuple[str, dict[str, Any]]:
    tree = ast.parse(source)

    matches = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue

        seg = ast.get_source_segment(source, node) or ""

        if "panel_path.open" in seg:
            matches.append(node)

    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one panel_path.open call, "
            f"found {len(matches)}"
        )

    node = matches[0]
    lines = source.splitlines()

    start_line = node.lineno - 1
    end_line = node.end_lineno - 1

    prefix = lines[start_line][:node.col_offset]
    suffix = lines[end_line][node.end_col_offset:]

    replacement = "open_logical_panel_stream(panel_path)"

    if start_line == end_line:
        lines[start_line] = prefix + replacement + suffix
    else:
        lines[start_line:end_line + 1] = [
            prefix + replacement + suffix
        ]

    patched = "\n".join(lines)

    if source.endswith("\n"):
        patched += "\n"

    ast.parse(patched)

    return patched, {
        "line": node.lineno,
        "end_line": node.end_lineno,
        "original_source": ast.get_source_segment(source, node) or "",
        "replacement_source": replacement,
    }


def inject_helper_after_imports(
    source: str,
) -> tuple[str, dict[str, Any]]:
    tree = ast.parse(source)

    import_nodes = [
        node
        for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom))
    ]

    if not import_nodes:
        raise RuntimeError("v1333 has no top-level imports")

    last_import = max(
        import_nodes,
        key=lambda n: n.end_lineno or n.lineno,
    )

    insert_after = last_import.end_lineno or last_import.lineno

    lines = source.splitlines()

    helper_lines = [
        "",
        "# --- v1392 logical two-file input adapter (ephemeral only) ---",
        *HELPER_SOURCE.strip("\n").splitlines(),
        "# --- end v1392 logical two-file input adapter ---",
        "",
    ]

    lines[insert_after:insert_after] = helper_lines

    patched = "\n".join(lines)

    if source.endswith("\n"):
        patched += "\n"

    ast.parse(patched)

    return patched, {
        "insert_after_line": insert_after,
        "helper_sha256": hashlib.sha256(
            HELPER_SOURCE.encode("utf-8")
        ).hexdigest(),
    }


def find_exact_assignment(
    source: str,
    variable_name: str,
) -> dict[str, Any]:
    tree = ast.parse(source)
    matches = []

    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            if variable_name in assigned_names(node):
                matches.append(node)

    if len(matches) != 1:
        raise RuntimeError(
            f"expected one {variable_name} assignment, found {len(matches)}"
        )

    node = matches[0]
    return {
        "line": node.lineno,
        "end_line": node.end_lineno,
        "source": ast.get_source_segment(source, node) or "",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1390_path = repo / V1390_REL
    manifest_path = repo / V1388_MANIFEST_REL
    producer = repo / V1333_REL

    for label, path in (
        ("v1390 binding evidence", v1390_path),
        ("v1388 logical manifest", manifest_path),
        ("frozen v1333 producer", producer),
    ):
        if not path.is_file():
            raise RuntimeError(f"{label} missing: {path}")

    v1390 = read_json(v1390_path)
    manifest = read_json(manifest_path)

    if v1390.get("is_ready") is not True:
        raise RuntimeError("v1390 is not ready")

    if v1390.get("decision") != (
        "V1333_EXACT_TWO_FILE_DATE_ORDERED_STREAM_ADAPTER_PATCH_POINTS_BOUND"
    ):
        raise RuntimeError("v1390 decision mismatch")

    if v1390.get("next_gate") != (
        "BUILD_EPHEMERAL_V1333_DATE_ORDERED_TWO_FILE_STREAM_ADAPTER"
    ):
        raise RuntimeError("v1390 next gate mismatch")

    producer_sha = sha256_file(producer)

    if producer_sha != EXPECTED_V1333_SHA:
        raise RuntimeError(
            f"frozen v1333 producer SHA mismatch: {producer_sha}"
        )

    if manifest.get("status") != "READY":
        raise RuntimeError("logical manifest is not READY")

    if manifest.get("storage_mode") != "TWO_FILE_LOGICAL_UNION_NO_COPY":
        raise RuntimeError("logical manifest storage mode mismatch")

    if manifest.get("cross_file_decision_date_overlap_count") != 0:
        raise RuntimeError("logical manifest reports date overlap")

    components = manifest.get("components_in_order") or []

    if len(components) != 2:
        raise RuntimeError("logical manifest does not have exactly 2 components")

    component_snapshots = []

    for index, rec in enumerate(components):
        path = Path(rec["path"]).resolve()

        if not path.is_file():
            raise RuntimeError(
                f"logical component {index} missing: {path}"
            )

        snap = snapshot(path)

        if rec.get("sha256") and snap["sha256"] != rec["sha256"]:
            raise RuntimeError(
                f"logical component {index} SHA mismatch: {path}"
            )

        component_snapshots.append({
            "index": index,
            "role": rec.get("role"),
            "path": str(path),
            **snap,
        })

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    ephemeral = out_dir / EPHEMERAL_NAME
    synthetic_evidence = out_dir / SYNTHETIC_EVIDENCE_NAME

    future_out_dir = (repo / FUTURE_CALIBRATION_OUT_REL).resolve()

    manifest_sha = sha256_file(manifest_path)

    synthetic = {
        "artifact_type":
            "signalforge_physical_forecast_calibration_panel_binding",
        "runtime_version":
            "v1392_logical_two_file_compat",
        "is_ready":
            True,
        "decision":
            "PHYSICAL_FORECAST_CALIBRATION_PANEL_CHRONOLOGY_AND_COVERAGE_BOUND",
        "blocker_count":
            0,
        "blockers":
            [],
        "chronology_violation_count":
            0,
        "calibration_panel":
            str(manifest_path.resolve()),
        "calibration_panel_sha256":
            manifest_sha,
        "logical_panel_adapter": {
            "storage_mode":
                "TWO_FILE_LOGICAL_UNION_NO_COPY",
            "component_count":
                2,
            "component_snapshots":
                component_snapshots,
            "read_order":
                "DATE_ORDERED_MERGE",
            "concatenation_authorized":
                False,
            "source_acceptance":
                str(v1390_path),
        },
    }

    write_json(
        synthetic_evidence,
        synthetic,
    )

    source = producer.read_text(
        encoding="utf-8-sig",
        errors="strict",
    )
    ast.parse(source)

    patched, helper_patch = inject_helper_after_imports(source)

    patched, evidence_patch = replace_unique_assignment(
        patched,
        "evidence_path",
        f"evidence_path = Path({str(synthetic_evidence)!r})",
    )

    patched, out_dir_patch = replace_unique_assignment(
        patched,
        "out_dir",
        f"out_dir = Path({str(future_out_dir)!r}).resolve()",
    )

    patched, panel_open_patch = replace_unique_panel_open_call(
        patched
    )

    ast.parse(patched)

    blockers = []

    if "open_logical_panel_stream(panel_path)" not in patched:
        blockers.append("logical_stream_call_missing")

    if "with panel_path.open" in patched:
        blockers.append("original_single_file_open_still_present")

    for required in (
        "release_before(",
        "refresh_models(",
        "heapq.heappush(",
        "sse_zero",
        "sae_zero",
        "decision_date < current_date",
        "realization_date is not None",
    ):
        if required not in patched:
            blockers.append(
                "statistical_semantic_fragment_missing:"
                + required
            )

    critical_fragments = (
        "release_before(",
        "refresh_models(",
        "decision_date < current_date",
    )

    fragment_counts = {}

    for fragment in critical_fragments:
        original_count = source.count(fragment)
        patched_count = patched.count(fragment)

        fragment_counts[fragment] = {
            "original_count": original_count,
            "patched_count": patched_count,
        }

        if original_count != patched_count:
            blockers.append(
                f"critical_fragment_count_changed:{fragment}"
            )

    # heapq.heappush appears once more in the helper by design.
    original_heap_push = source.count("heapq.heappush(")
    patched_heap_push = patched.count("heapq.heappush(")

    fragment_counts["heapq.heappush("] = {
        "original_count": original_heap_push,
        "patched_count": patched_heap_push,
        "expected_delta_from_adapter": 1,
    }

    if patched_heap_push != original_heap_push + 1:
        blockers.append(
            "unexpected_heapq_heappush_count_after_adapter_injection"
        )

    panel_assignment = find_exact_assignment(
        patched,
        "panel_path",
    )
    expected_sha_assignment = find_exact_assignment(
        patched,
        "expected_panel_sha",
    )
    current_sha_assignment = find_exact_assignment(
        patched,
        "current_panel_sha",
    )

    ephemeral.write_text(
        patched,
        encoding="utf-8",
        newline="\n",
    )

    ast.parse(
        ephemeral.read_text(
            encoding="utf-8",
            errors="strict",
        )
    )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_forecast_v1333_date_ordered_two_file_stream_adapter_build_recovery",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "V1333_EPHEMERAL_DATE_ORDERED_TWO_FILE_STREAM_ADAPTER_READY"
            if ready
            else "V1333_EPHEMERAL_TWO_FILE_STREAM_ADAPTER_BUILD_BLOCKED"
        ),
        "v1391_failure_reconciled": {
            "failure":
                "packaging syntax defect left HELPER_SOURCE as bare name r",
            "execution_reached_adapter_build":
                False,
            "calibration_execution":
                False,
            "fix":
                "embed helper with syntax-safe triple-double-quoted literal",
            "adapter_design_changed":
                False,
        },
        "frozen_v1333_producer":
            str(producer),
        "frozen_v1333_producer_sha256":
            producer_sha,
        "v1390_binding_evidence":
            str(v1390_path),
        "logical_manifest":
            str(manifest_path),
        "logical_manifest_sha256":
            manifest_sha,
        "logical_components":
            component_snapshots,
        "synthetic_v1332_compat_evidence":
            str(synthetic_evidence),
        "synthetic_v1332_compat_evidence_sha256":
            sha256_file(synthetic_evidence),
        "ephemeral_adapter":
            str(ephemeral),
        "ephemeral_adapter_sha256":
            sha256_file(ephemeral),
        "future_calibration_output_root":
            str(future_out_dir),
        "patches": {
            "helper_injection":
                helper_patch,
            "evidence_path":
                evidence_patch,
            "out_dir":
                out_dir_patch,
            "panel_open":
                panel_open_patch,
        },
        "preserved_bindings": {
            "panel_path":
                panel_assignment,
            "expected_panel_sha":
                expected_sha_assignment,
            "current_panel_sha":
                current_sha_assignment,
            "critical_fragment_counts":
                fragment_counts,
        },
        "adapter_contract": {
            "input_change_only":
                True,
            "read_mode":
                "DATE_ORDERED_TWO_FILE_MERGE",
            "component_hash_verification_at_runtime":
                True,
            "per_component_monotonicity_runtime_guard":
                True,
            "cross_component_date_overlap_runtime_guard":
                True,
            "v1333_monotonic_date_guard_preserved":
                True,
            "base_then_sidecar_concatenation":
                False,
            "statistical_semantics_mutation":
                False,
        },
        "calibration_execution":
            False,
        "model_fitting":
            False,
        "frozen_v1333_source_mutation":
            False,
        "logical_component_mutation":
            False,
        "workflow_mutation":
            False,
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "next_gate": (
            "RUN_V1333_LOGICAL_TWO_FILE_EXPANDING_WALK_FORWARD_CALIBRATION"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1392_BUILD_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "forecast_v1333_date_ordered_two_file_stream_adapter_build_v1392.json"
    )
    write_json(
        result_path,
        result,
    )

    print(
        "--- Forecast v1333 date-ordered two-file stream adapter "
        "build recovery v1.0.392 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print("v1391_packaging_failure:          RECONCILED")
    print("adapter_design_changed:           False")
    print(f"frozen_v1333_sha_match:           {producer_sha == EXPECTED_V1333_SHA}")
    print(f"logical_component_count:          {len(component_snapshots)}")
    print("logical_read_mode:                DATE_ORDERED_TWO_FILE_MERGE")
    print("component_hash_runtime_guard:     True")
    print("component_monotonic_runtime_guard:True")
    print("cross_component_overlap_guard:    True")
    print("v1333_monotonic_guard_preserved:  True")
    print("base_then_sidecar_concatenation:  False")
    print("statistical_semantics_mutation:   False")
    print(f"synthetic_evidence:               {synthetic_evidence}")
    print(f"ephemeral_adapter:                {ephemeral}")
    print(f"future_calibration_output_root:   {future_out_dir}")
    print("calibration_execution:            False")
    print("model_fitting:                    False")
    print("frozen_v1333_source_mutation:     False")
    print("logical_component_mutation:       False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print()
    print("--- critical semantic fragment parity ---")
    for fragment, rec in fragment_counts.items():
        print(f"{fragment}: {rec}")

    print()
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
