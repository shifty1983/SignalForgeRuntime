from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

VERSION = "1.0.58"
STAGE_DECISION = "FORECAST_FROZEN_V148_READY"
ACCEPTED_THROUGH = "02_forecast_frozen_v148"
NEXT_GATE = "RUN_03_OPPORTUNITY_V1_5_19"

REL_STAGE_SUMMARY = Path("artifacts/current_run/02_forecast/forecast_stage_summary.json")
REL_CONTRACT = Path("workflow/current/workflow_contract.json")
REL_LEDGER = Path("workflow/current/workflow_ledger.md")
REL_MANIFEST = Path("artifacts/current_run/workflow_manifest.json")

EXPECTED = {
    "decision_date": "2026-08-27",
    "daily_rows": 250239,
    "daily_symbols": 193,
    "daily_dates": 1317,
    "history_rows": 1232271,
    "history_symbols": 193,
    "history_chronology": 0,
    "forecast_count": 965,
    "forecast_symbols": 193,
    "forecast_horizons": 5,
    "forecast_chronology": 0,
    "forecast_missing_fields": 0,
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return value


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, indent=2, sort_keys=False, ensure_ascii=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(tmp, path)


def atomic_text(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="ascii", newline="\n")
    os.replace(tmp, path)


def sum_missing_fields(value: Any) -> int:
    if not isinstance(value, Mapping):
        return -1
    total = 0
    for item in value.values():
        try:
            total += int(item)
        except Exception:
            return -1
    return total


def validate_stage(repo: Path) -> dict[str, Any]:
    summary_path = repo / REL_STAGE_SUMMARY
    if not summary_path.is_file():
        raise RuntimeError(f"Stage 02 summary missing: {summary_path}")

    s = read_json(summary_path)
    blockers: list[str] = []

    if s.get("is_ready") is not True:
        blockers.append(f"is_ready={s.get('is_ready')!r}")
    if s.get("decision") != STAGE_DECISION:
        blockers.append(f"decision={s.get('decision')!r}")
    if s.get("decision_date") != EXPECTED["decision_date"]:
        blockers.append(
            f"decision_date:{s.get('decision_date')!r}!="
            f"{EXPECTED['decision_date']!r}"
        )
    if s.get("current_data_only") is not True:
        blockers.append("current_data_only_not_true")
    if s.get("historical_data_artifacts_reused") is not False:
        blockers.append("historical_data_artifacts_reused_not_false")
    if s.get("tracker_mutated") is not False:
        blockers.append("stage_runtime_tracker_mutated")

    a = s.get("02A") or {}
    b = s.get("02B") or {}
    c = s.get("02C") or {}

    checks = [
        ("02A.decision", a.get("decision"), "FORECAST_NUMERIC_DAILY_STATE_READY"),
        ("02A.row_count", a.get("row_count"), EXPECTED["daily_rows"]),
        ("02A.symbol_count", a.get("symbol_count"), EXPECTED["daily_symbols"]),
        ("02A.date_count", a.get("date_count"), EXPECTED["daily_dates"]),
        ("02B.decision", b.get("decision"), "FORECAST_HISTORY_READY"),
        ("02B.row_count", b.get("row_count"), EXPECTED["history_rows"]),
        ("02B.symbol_count", b.get("symbol_count"), EXPECTED["history_symbols"]),
        (
            "02B.chronology_violation_count",
            b.get("chronology_violation_count"),
            EXPECTED["history_chronology"],
        ),
        ("02C.decision", c.get("decision"), "FROZEN_FORECAST_V148_READY"),
        ("02C.forecast_count", c.get("forecast_count"), EXPECTED["forecast_count"]),
        ("02C.symbol_count", c.get("symbol_count"), EXPECTED["forecast_symbols"]),
        ("02C.horizon_count", c.get("horizon_count"), EXPECTED["forecast_horizons"]),
        (
            "02C.chronology_failure_count",
            c.get("chronology_failure_count"),
            EXPECTED["forecast_chronology"],
        ),
    ]
    for label, actual, expected in checks:
        if actual != expected:
            blockers.append(f"{label}:{actual!r}!={expected!r}")

    missing_total = sum_missing_fields(c.get("missing_field_counts"))
    if missing_total != EXPECTED["forecast_missing_fields"]:
        blockers.append(
            f"02C.missing_field_total:{missing_total}!="
            f"{EXPECTED['forecast_missing_fields']}"
        )

    # Coverage is intentionally recorded, not forced to 1.0. The current raw
    # Market authority has two legitimate physical symbol/date gaps.
    underlying_coverage = float(a.get("underlying_price_coverage") or 0.0)
    atm_coverage = float(a.get("atm_iv_coverage") or 0.0)
    if underlying_coverage < 0.99999:
        blockers.append(
            f"02A.underlying_price_coverage:{underlying_coverage}<0.99999"
        )
    if atm_coverage != 1.0:
        blockers.append(f"02A.atm_iv_coverage:{atm_coverage}!=1.0")

    for phase, obj in (("02A", a), ("02B", b), ("02C", c)):
        output = Path(str(obj.get("output_path") or ""))
        if not output.is_file():
            blockers.append(f"{phase}.output_missing:{output}")
            continue
        expected_sha = str(obj.get("output_sha256") or "")
        actual_sha = sha256_file(output)
        if not expected_sha or expected_sha != actual_sha:
            blockers.append(f"{phase}.output_sha256_mismatch")

    if blockers:
        raise RuntimeError(
            "Stage 02 tracker acceptance physical gate failed:\n  "
            + "\n  ".join(blockers)
        )

    return {
        "stage_id": "02",
        "name": "forecast_frozen_v1_4_8",
        "state": "accepted",
        "status": "accepted",
        "decision": STAGE_DECISION,
        "decision_date": EXPECTED["decision_date"],
        "daily_state": {
            "row_count": a["row_count"],
            "symbol_count": a["symbol_count"],
            "date_count": a["date_count"],
            "underlying_price_coverage": a["underlying_price_coverage"],
            "atm_iv_coverage": a["atm_iv_coverage"],
            "skew_coverage": a["skew_coverage"],
            "term_structure_coverage": a["term_structure_coverage"],
            "output_path": a["output_path"],
            "output_sha256": a["output_sha256"],
        },
        "forecast_history": {
            "row_count": b["row_count"],
            "symbol_count": b["symbol_count"],
            "chronology_violation_count": b["chronology_violation_count"],
            "output_path": b["output_path"],
            "output_sha256": b["output_sha256"],
        },
        "forecast": {
            "forecast_count": c["forecast_count"],
            "symbol_count": c["symbol_count"],
            "horizon_count": c["horizon_count"],
            "chronology_failure_count": c["chronology_failure_count"],
            "missing_field_counts": c["missing_field_counts"],
            "state_regime": c["state_regime"],
            "output_path": c["output_path"],
            "output_sha256": c["output_sha256"],
        },
        "stage_summary": str(REL_STAGE_SUMMARY).replace("/", "\\"),
        "next_stage": "03",
    }


def mutate_stage_objects(node: Any, evidence: Mapping[str, Any]) -> int:
    changed = 0
    if isinstance(node, dict):
        stage_id = str(node.get("stage_id") or "").upper()
        if stage_id == "02":
            node["state"] = "accepted"
            if "status" in node:
                node["status"] = "accepted"
            node["decision"] = STAGE_DECISION
            node["decision_date"] = EXPECTED["decision_date"]
            node["blocker_count"] = 0
            node["downstream"] = "03"
            node["summary"] = evidence["stage_summary"]
            changed += 1
        elif stage_id == "03":
            node["state"] = "next"
            if "status" in node:
                node["status"] = "next"
            if "waiting_inputs" in node:
                node["waiting_inputs"] = []
            changed += 1

        for value in list(node.values()):
            changed += mutate_stage_objects(value, evidence)
    elif isinstance(node, list):
        for value in node:
            changed += mutate_stage_objects(value, evidence)
    return changed


def replace_flow_values(node: Any) -> int:
    changed = 0
    if isinstance(node, dict):
        for key, value in list(node.items()):
            lk = str(key).lower()
            if lk == "next_gate" and isinstance(value, str):
                upper = value.upper()
                if "02_FORECAST" in upper or "03_OPPORTUNITY" in upper:
                    if value != NEXT_GATE:
                        node[key] = NEXT_GATE
                        changed += 1
            elif lk == "accepted_through" and isinstance(value, str):
                if value in {"01D_unified_state_feature_history", ACCEPTED_THROUGH}:
                    if value != ACCEPTED_THROUGH:
                        node[key] = ACCEPTED_THROUGH
                        changed += 1
            changed += replace_flow_values(node[key])
    elif isinstance(node, list):
        for value in node:
            changed += replace_flow_values(value)
    return changed


def update_contract(
    contract: dict[str, Any],
    evidence: Mapping[str, Any],
    updated: str,
) -> dict[str, Any]:
    blob = json.dumps(contract, sort_keys=True)
    if (
        "frozen v1.4.8" not in blob
        and "frozen_v1.4.8" not in blob
        and '"stage_id": "02"' not in blob
    ):
        raise RuntimeError("workflow_contract.json lacks expected Stage 02")

    mutate_stage_objects(contract, evidence)
    replace_flow_values(contract)

    accepted = contract.setdefault("accepted", {})
    if isinstance(accepted, dict):
        accepted["forecast_frozen_v148"] = dict(evidence)

    active = contract.setdefault("active_workflow", {})
    if isinstance(active, dict):
        active["accepted_through"] = ACCEPTED_THROUGH
        active["coverage_through"] = EXPECTED["decision_date"]
        active["decision"] = STAGE_DECISION
        active["next_gate"] = NEXT_GATE
        active["updated_utc"] = updated

    contract["updated_utc"] = updated
    return contract


def update_manifest(
    manifest: dict[str, Any],
    evidence: Mapping[str, Any],
    updated: str,
) -> dict[str, Any]:
    mutate_stage_objects(manifest, evidence)
    replace_flow_values(manifest)

    active = manifest.setdefault("active_workflow", {})
    if not isinstance(active, dict):
        raise RuntimeError("workflow_manifest active_workflow is not an object")

    active["accepted_through"] = ACCEPTED_THROUGH
    active["coverage_through"] = EXPECTED["decision_date"]
    active["decision"] = STAGE_DECISION
    active["next_gate"] = NEXT_GATE
    active["updated_utc"] = updated

    accepted = active.setdefault("accepted", {})
    if isinstance(accepted, dict):
        accepted["02_forecast_frozen_v148"] = dict(evidence)

    manifest["updated_utc"] = updated
    return manifest


LEDGER_BEGIN = "<!-- SIGNALFORGE_ACTIVE_WORKFLOW_STATUS_BEGIN -->"
LEDGER_END = "<!-- SIGNALFORGE_ACTIVE_WORKFLOW_STATUS_END -->"


def update_ledger(
    original: str,
    evidence: Mapping[str, Any],
    updated: str,
) -> str:
    pattern = re.compile(
        re.escape(LEDGER_BEGIN) + r".*?" + re.escape(LEDGER_END) + r"\n*",
        flags=re.DOTALL,
    )
    cleaned = pattern.sub("", original)

    a = evidence["daily_state"]
    b = evidence["forecast_history"]
    c = evidence["forecast"]

    block = f"""{LEDGER_BEGIN}
## Active Workflow Status

```text
coverage    : through {EXPECTED["decision_date"]}
accepted    : through 02 Forecast frozen v1.4.8
next gate   : {NEXT_GATE}
```

### Stage status

- 01A FRED Weekly State: ACCEPTED
- 01B1 Current Asset Behavior: ACCEPTED
- 01B2 Full-Calendar Regime Date Map: ACCEPTED
- 01B3 Historical Asset Behavior: ACCEPTED
- 01C Historical Option State: ACCEPTED
- 01D Unified State Feature History: ACCEPTED
- 02 Forecast frozen v1.4.8: ACCEPTED ({STAGE_DECISION})
- 03 Opportunity v1.5.19: NEXT
- 04 Strategy-family eligibility: WAITING
- 05 Construction: WAITING
- 06 Outcomes: WAITING
- 07 Expectancy: WAITING
- 08 Ranking / selection / portfolio: WAITING

### 02 accepted evidence

- Decision date: {EXPECTED["decision_date"]}
- 02A daily rows: {a["row_count"]:,}
- 02A symbols: {a["symbol_count"]}
- 02A dates: {a["date_count"]:,}
- 02A underlying-price coverage: {a["underlying_price_coverage"]:.6f}
- 02A ATM-IV coverage: {a["atm_iv_coverage"]:.6f}
- 02A skew coverage: {a["skew_coverage"]:.6f}
- 02A term-structure coverage: {a["term_structure_coverage"]:.6f}
- 02B Forecast-history rows: {b["row_count"]:,}
- 02B chronology violations: {b["chronology_violation_count"]}
- 02C forecasts: {c["forecast_count"]:,}
- 02C symbols: {c["symbol_count"]}
- 02C horizons: {c["horizon_count"]}
- 02C chronology failures: {c["chronology_failure_count"]}
- 02C missing forecast fields: {sum_missing_fields(c["missing_field_counts"])}
- 02C state regime: {c["state_regime"]}
- Stage summary: `{evidence["stage_summary"]}`
- Tracker update: {updated}

The managed block above is the active structural workflow state. Older narrative
below is retained only as historical workflow context.

{LEDGER_END}

"""
    lines = cleaned.splitlines(keepends=True)
    if lines and lines[0].startswith("#"):
        return (
            lines[0].rstrip("\r\n")
            + "\n\n"
            + block
            + "".join(lines[1:]).lstrip("\r\n")
        )
    return block + cleaned.lstrip("\r\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, required=True)
    args = ap.parse_args()

    repo = args.repo.resolve()
    contract_path = repo / REL_CONTRACT
    ledger_path = repo / REL_LEDGER
    manifest_path = repo / REL_MANIFEST

    for path in (contract_path, ledger_path, manifest_path):
        if not path.is_file():
            raise RuntimeError(f"required tracker surface missing: {path}")

    evidence = validate_stage(repo)

    print("\n--- physical Stage 02 gate ---")
    print(f"decision:                {evidence['decision']}")
    print(f"decision date:           {evidence['decision_date']}")
    print(f"02A daily rows:          {evidence['daily_state']['row_count']:,}")
    print(f"02A symbols:             {evidence['daily_state']['symbol_count']}")
    print(f"02A dates:               {evidence['daily_state']['date_count']:,}")
    print(
        f"02A underlying coverage: "
        f"{evidence['daily_state']['underlying_price_coverage']:.6f}"
    )
    print(f"02B history rows:        {evidence['forecast_history']['row_count']:,}")
    print(
        f"02B chronology failures: "
        f"{evidence['forecast_history']['chronology_violation_count']}"
    )
    print(f"02C forecasts:           {evidence['forecast']['forecast_count']:,}")
    print(f"02C symbols:             {evidence['forecast']['symbol_count']}")
    print(f"02C horizons:            {evidence['forecast']['horizon_count']}")
    print(
        f"02C chronology failures: "
        f"{evidence['forecast']['chronology_failure_count']}"
    )
    print(
        f"02C missing fields:      "
        f"{sum_missing_fields(evidence['forecast']['missing_field_counts'])}"
    )

    updated = utc_now()
    contract = update_contract(read_json(contract_path), evidence, updated)
    manifest = update_manifest(read_json(manifest_path), evidence, updated)
    ledger = update_ledger(
        ledger_path.read_text(encoding="utf-8-sig"),
        evidence,
        updated,
    )

    atomic_json(contract_path, contract)
    atomic_text(ledger_path, ledger)
    atomic_json(manifest_path, manifest)

    # Read-back gate.
    c_blob = json.dumps(read_json(contract_path), sort_keys=True)
    m_blob = json.dumps(read_json(manifest_path), sort_keys=True)
    l_blob = ledger_path.read_text(encoding="ascii")

    blockers: list[str] = []
    for label, blob in (("contract", c_blob), ("manifest", m_blob)):
        if STAGE_DECISION not in blob:
            blockers.append(f"{label}_missing_stage02_decision")
        if ACCEPTED_THROUGH not in blob:
            blockers.append(f"{label}_missing_accepted_through")
        if NEXT_GATE not in blob:
            blockers.append(f"{label}_missing_next_gate")

    if "02 Forecast frozen v1.4.8: ACCEPTED" not in l_blob:
        blockers.append("ledger_stage02_not_accepted")
    if "03 Opportunity v1.5.19: NEXT" not in l_blob:
        blockers.append("ledger_stage03_not_next")
    if f"next gate   : {NEXT_GATE}" not in l_blob:
        blockers.append("ledger_next_gate_wrong")

    if blockers:
        raise RuntimeError(
            "Stage 02 tracker read-back verification failed:\n  "
            + "\n  ".join(blockers)
        )

    print("\n--- tracker acceptance compact ---")
    print("02 Forecast:     ACCEPTED")
    print("03 Opportunity:  NEXT")
    print(f"accepted through:{ACCEPTED_THROUGH}")
    print(f"next gate:       {NEXT_GATE}")
    print("contract:        updated")
    print("ledger:          updated")
    print("manifest:        updated")
    print("decision:        WORKFLOW_TRACKER_ADVANCED_THROUGH_02")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
