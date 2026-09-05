
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

VERSION = "1.0.324"

V1323_REL = Path(
    "artifacts/current_run/"
    "04_v148_one_date_quantile_optimized_shadow_v1323/"
    "v148_one_date_quantile_optimized_shadow_v1323.json"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_v148_one_date_quantile_shadow_validator_reconciliation_v1324"
)

COMPACT_START = "--- calibrated Forecasting freeze replay compact ---"

ACCEPTED_RE = re.compile(
    r"\[(\d+)/(\d+)\]\s+(\d{4}-\d{2}-\d{2})\s+"
    r"ACCEPTED\b.*?rows=(\d+)\s+horizons=\[([^\]]+)\]\s+"
    r"elapsed=([0-9.]+)s",
    re.IGNORECASE,
)

KV_RE = re.compile(r"^\s*([^:]+):\s*(.*?)\s*$")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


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


def parse_bool(text: str) -> bool | None:
    low = text.strip().lower()
    if low == "true":
        return True
    if low == "false":
        return False
    return None


def parse_int(text: str) -> int | None:
    try:
        return int(text.strip().replace(",", ""))
    except Exception:
        return None


def parse_missing_counts(text: str) -> dict[str, int] | None:
    # The runner emits a Python dict literal with only string keys/int values.
    try:
        import ast
        value = ast.literal_eval(text.strip())
    except Exception:
        return None

    if not isinstance(value, dict):
        return None

    out = {}
    for key, val in value.items():
        try:
            out[str(key)] = int(val)
        except Exception:
            return None
    return out


def parse_runner_stdout(path: Path) -> dict[str, Any]:
    text = path.read_text(
        encoding="utf-8",
        errors="replace",
    )
    lines = text.splitlines()

    compact_blocks = []
    for idx, line in enumerate(lines):
        if line.strip() != COMPACT_START:
            continue

        data = {}
        for next_line in lines[idx + 1:]:
            if next_line.startswith("--- ") and data:
                break
            m = KV_RE.match(next_line)
            if not m:
                continue
            key = m.group(1).strip().lower().replace(" ", "_")
            value = m.group(2).strip()
            data[key] = value

        compact_blocks.append(data)

    if not compact_blocks:
        raise RuntimeError(
            f"no calibrated Forecasting compact block found in {path}"
        )

    compact = compact_blocks[-1]

    accepted_matches = list(ACCEPTED_RE.finditer(text))
    if not accepted_matches:
        raise RuntimeError(
            f"no ACCEPTED materialization record found in {path}"
        )

    accepted_m = accepted_matches[-1]
    accepted_horizons = [
        int(piece.strip())
        for piece in accepted_m.group(5).split(",")
        if piece.strip()
    ]

    missing = parse_missing_counts(
        compact.get("missing_field_counts", "")
    )

    result = {
        "stdout": str(path),
        "stdout_sha256": sha256_file(path),
        "compact": {
            "is_ready": parse_bool(
                compact.get("is_ready", "")
            ),
            "decision_date":
                compact.get("decision_date"),
            "forecast_count": parse_int(
                compact.get("forecast_count", "")
            ),
            "symbols": parse_int(
                compact.get("symbols", "")
            ),
            "horizons": parse_int(
                compact.get("horizons", "")
            ),
            "chronology_failures": parse_int(
                compact.get("chronology_failures", "")
            ),
            "missing_field_counts": missing,
            "strategy_selection_used": parse_bool(
                compact.get("strategy_selection_used", "")
            ),
            "current_workflow_changed": parse_bool(
                compact.get("current_workflow_changed", "")
            ),
        },
        "accepted": {
            "index": int(accepted_m.group(1)),
            "total": int(accepted_m.group(2)),
            "decision_date": accepted_m.group(3),
            "rows": int(accepted_m.group(4)),
            "horizons": accepted_horizons,
            "elapsed_seconds": float(accepted_m.group(6)),
        },
    }

    return result


def find_summary(root: Path, decision_date: str) -> Path | None:
    candidates = list(
        root.rglob(
            "calibrated_multi_target_forecast_replay_summary.json"
        )
    )

    scored = []
    for path in candidates:
        score = 0
        if decision_date in str(path):
            score += 100
        try:
            data = read_json(path)
        except Exception:
            continue

        raw = json.dumps(data, sort_keys=True, default=str)
        if decision_date in raw:
            score += 100
        if "965" in raw:
            score += 10

        scored.append((score, path.resolve()))

    if not scored:
        return None

    scored.sort(
        key=lambda x: (-x[0], str(x[1]).lower())
    )
    return scored[0][1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    evidence_path = repo / V1323_REL

    if not evidence_path.is_file():
        raise RuntimeError(
            f"missing v1323 evidence: {evidence_path}"
        )

    e1323 = read_json(evidence_path)

    # v1323 is expected to be blocked ONLY by its incorrect row-schema validator.
    if (
        e1323.get("decision")
        != "V148_ONE_DATE_QUANTILE_BATCH_SHADOW_BLOCKED"
    ):
        raise RuntimeError(
            f"unexpected v1323 decision: {e1323.get('decision')}"
        )

    reported_blockers = e1323.get("blockers") or []

    expected_reported_blockers = {
        "baseline_horizon_count:0!=5",
        "baseline_missing_required_fields:10615",
    }

    if set(reported_blockers) != expected_reported_blockers:
        raise RuntimeError(
            "v1323 blockers differ from the exact validator defect "
            f"authorized for reconciliation: {reported_blockers}"
        )

    if e1323.get("canonical_progress_mutation") is not False:
        raise RuntimeError(
            "v1323 indicates canonical progress mutation"
        )

    parity = e1323.get("parity") or {}
    performance = e1323.get("performance") or {}
    baseline = e1323.get("baseline") or {}
    optimized = e1323.get("optimized") or {}

    blockers = []

    if parity.get("exact_row_objects_equal") is not True:
        blockers.append("v1323_exact_row_objects_not_equal")

    if parity.get("exact_file_bytes_equal") is not True:
        blockers.append("v1323_exact_file_bytes_not_equal")

    if (
        parity.get("baseline_normalized_sha256")
        != parity.get("optimized_normalized_sha256")
    ):
        blockers.append("v1323_normalized_sha256_mismatch")

    speedup = performance.get("date_compute_speedup")
    try:
        speedup = float(speedup)
    except Exception:
        speedup = None

    if speedup is None or speedup <= 1.10:
        blockers.append(
            f"v1323_speedup_not_material:{speedup}"
        )

    baseline_stdout = Path(
        baseline.get("stdout", "")
    )
    optimized_stdout = Path(
        optimized.get("stdout", "")
    )

    if not baseline_stdout.is_file():
        blockers.append(
            f"baseline_stdout_missing:{baseline_stdout}"
        )
    if not optimized_stdout.is_file():
        blockers.append(
            f"optimized_stdout_missing:{optimized_stdout}"
        )

    if blockers:
        raise RuntimeError(
            "v1323 core evidence not sufficient for validator reconciliation: "
            + "; ".join(blockers)
        )

    baseline_run = parse_runner_stdout(
        baseline_stdout
    )
    optimized_run = parse_runner_stdout(
        optimized_stdout
    )

    decision_date = e1323.get("decision_date")

    for label, run in (
        ("baseline", baseline_run),
        ("optimized", optimized_run),
    ):
        compact = run["compact"]
        accepted = run["accepted"]

        if compact["is_ready"] is not True:
            blockers.append(
                f"{label}_compact_is_ready_not_true"
            )
        if compact["decision_date"] != decision_date:
            blockers.append(
                f"{label}_compact_decision_date:"
                f"{compact['decision_date']}!={decision_date}"
            )
        if compact["forecast_count"] != 965:
            blockers.append(
                f"{label}_forecast_count:"
                f"{compact['forecast_count']}!=965"
            )
        if compact["symbols"] != 193:
            blockers.append(
                f"{label}_symbol_count:"
                f"{compact['symbols']}!=193"
            )
        if compact["horizons"] != 5:
            blockers.append(
                f"{label}_horizon_count:"
                f"{compact['horizons']}!=5"
            )
        if compact["chronology_failures"] != 0:
            blockers.append(
                f"{label}_chronology_failures:"
                f"{compact['chronology_failures']}"
            )

        missing = compact["missing_field_counts"]
        if not isinstance(missing, dict):
            blockers.append(
                f"{label}_missing_field_counts_unparseable"
            )
        elif sum(missing.values()) != 0:
            blockers.append(
                f"{label}_missing_field_total:"
                f"{sum(missing.values())}"
            )

        if compact["strategy_selection_used"] is not False:
            blockers.append(
                f"{label}_strategy_selection_used_not_false"
            )
        if compact["current_workflow_changed"] is not False:
            blockers.append(
                f"{label}_workflow_changed_not_false"
            )

        if accepted["decision_date"] != decision_date:
            blockers.append(
                f"{label}_accepted_date:"
                f"{accepted['decision_date']}!={decision_date}"
            )
        if accepted["rows"] != 965:
            blockers.append(
                f"{label}_accepted_rows:"
                f"{accepted['rows']}!=965"
            )
        if accepted["horizons"] != [5, 10, 20, 40, 60]:
            blockers.append(
                f"{label}_accepted_horizons:"
                f"{accepted['horizons']}"
            )

    if (
        baseline_run["compact"]
        != optimized_run["compact"]
    ):
        blockers.append(
            "baseline_optimized_compact_contracts_differ"
        )

    if (
        baseline_run["accepted"]["decision_date"]
        != optimized_run["accepted"]["decision_date"]
    ):
        blockers.append(
            "baseline_optimized_accepted_dates_differ"
        )

    # Summary JSONs are retained as supplementary provenance when discoverable.
    baseline_root = Path(
        baseline.get("root", "")
    )
    optimized_root = Path(
        optimized.get("root", "")
    )

    baseline_summary = (
        find_summary(
            baseline_root,
            decision_date,
        )
        if baseline_root.is_dir()
        else None
    )
    optimized_summary = (
        find_summary(
            optimized_root,
            decision_date,
        )
        if optimized_root.is_dir()
        else None
    )

    ready = not blockers

    result = {
        "artifact_type":
            "signalforge_v148_one_date_quantile_shadow_validator_reconciliation",
        "runtime_version": VERSION,
        "is_ready": ready,
        "decision": (
            "V148_ONE_DATE_QUANTILE_BATCH_SHADOW_EXACT_PARITY_AND_SPEEDUP_PROVEN"
            if ready
            else "V148_ONE_DATE_QUANTILE_SHADOW_VALIDATOR_RECONCILIATION_BLOCKED"
        ),
        "source_evidence": str(evidence_path),
        "source_evidence_sha256":
            sha256_file(evidence_path),
        "reconciled_v1323_blockers":
            reported_blockers,
        "validator_defect": {
            "description":
                "v1323 incorrectly assumed horizon and Forecast output fields "
                "were top-level replay-row keys. The accepted calibrated "
                "Forecast replay contract is emitted by the runner compact "
                "summary and ACCEPTED materialization record.",
            "historical_replay_rerun": False,
            "forecast_source_mutation": False,
            "canonical_progress_mutation": False,
        },
        "decision_date": decision_date,
        "baseline_runner_contract":
            baseline_run,
        "optimized_runner_contract":
            optimized_run,
        "baseline_summary_json": (
            str(baseline_summary)
            if baseline_summary else None
        ),
        "optimized_summary_json": (
            str(optimized_summary)
            if optimized_summary else None
        ),
        "parity": parity,
        "performance": performance,
        "accepted_contract": {
            "forecast_count": 965,
            "symbols": 193,
            "horizon_count": 5,
            "horizons": [5, 10, 20, 40, 60],
            "chronology_failures": 0,
            "missing_required_forecast_fields": 0,
            "strategy_selection_used": False,
            "current_workflow_changed": False,
            "exact_file_bytes_equal":
                parity.get("exact_file_bytes_equal"),
            "exact_row_objects_equal":
                parity.get("exact_row_objects_equal"),
            "date_compute_speedup":
                speedup,
        },
        "blocker_count": len(blockers),
        "blockers": blockers,
        "next_gate": (
            "INTEGRATE_PROVEN_QUANTILE_BATCHING_IN_RESUMABLE_SHADOW_ADAPTER_AND_VALIDATE_TWO_DATE_PARITY"
            if ready
            else "RECONCILE_ONLY_REPORTED_ONE_DATE_VALIDATOR_RECONCILIATION_BLOCKER"
        ),
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    result_path = (
        out_dir
        / "v148_one_date_quantile_shadow_validator_reconciliation_v1324.json"
    )
    write_json(
        result_path,
        result,
    )

    print(
        "--- v1.4.8 one-date quantile shadow validator reconciliation v1.0.324 ---"
    )
    print(f"repository root:              {repo}")
    print(f"v1323 evidence:               {evidence_path}")
    print("historical Forecast rerun:    NO")
    print("canonical progress mutation:  NO")
    print("Forecast source mutation:     NO")
    print()
    print("--- runner-authoritative contract ---")
    print(f"decision date:                {decision_date}")
    print(
        f"baseline forecasts:           "
        f"{baseline_run['compact']['forecast_count']}"
    )
    print(
        f"baseline symbols:             "
        f"{baseline_run['compact']['symbols']}"
    )
    print(
        f"baseline horizons:            "
        f"{baseline_run['compact']['horizons']}"
    )
    print(
        f"baseline missing total:       "
        f"{sum(baseline_run['compact']['missing_field_counts'].values())}"
    )
    print(
        f"optimized forecasts:          "
        f"{optimized_run['compact']['forecast_count']}"
    )
    print(
        f"optimized symbols:            "
        f"{optimized_run['compact']['symbols']}"
    )
    print(
        f"optimized horizons:           "
        f"{optimized_run['compact']['horizons']}"
    )
    print(
        f"optimized missing total:      "
        f"{sum(optimized_run['compact']['missing_field_counts'].values())}"
    )
    print()
    print("--- retained v1323 parity/performance ---")
    print(
        f"exact file bytes equal:       "
        f"{parity.get('exact_file_bytes_equal')}"
    )
    print(
        f"exact row objects equal:      "
        f"{parity.get('exact_row_objects_equal')}"
    )
    print(
        f"date compute speedup:         "
        f"{speedup:.3f}x"
    )
    print()
    print("--- compact result ---")
    print(f"is_ready:                     {ready}")
    print(f"decision:                     {result['decision']}")
    print(
        f"reconciled_blocker_count:     "
        f"{len(reported_blockers)}"
    )
    print(
        f"exact_row_parity:             "
        f"{parity.get('exact_row_objects_equal')}"
    )
    print(
        f"date_compute_speedup:         "
        f"{speedup:.3f}"
    )
    print("historical_replay_rerun:      False")
    print("canonical_progress_mutation:  False")
    print(f"blocker_count:                {len(blockers)}")
    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")
    print(f"next_gate:                    {result['next_gate']}")
    print(f"evidence:                     {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
