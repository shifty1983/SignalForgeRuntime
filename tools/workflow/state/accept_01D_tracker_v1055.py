from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.55"
DECISION = "UNIFIED_STATE_FEATURE_HISTORY_READY"
NEXT_GATE = "RUN_02_FORECAST_FROZEN_V1_4_8"
ACCEPTED_THROUGH = "01D_unified_state_feature_history"

EXPECTED = {
    "output_rows": 250239,
    "symbols": 193,
    "dates": 1317,
    "minimum_date": "2021-06-01",
    "maximum_date": "2026-08-27",
    "missing_regime_pairs": 0,
    "missing_asset_pairs": 0,
    "missing_option_pairs": 3942,
    "duplicate_symbol_date": 0,
    "gldm_present": False,
}

REL_SUMMARY = Path(
    "artifacts/current_run/01_state/unified_feature_history/refresh_summary.json"
)
REL_ROWS = Path(
    "artifacts/current_run/01_state/unified_feature_history/"
    "signalforge_historical_regime_asset_options_alignment_rows.jsonl"
)
REL_CONTRACT = Path("workflow/current/workflow_contract.json")
REL_LEDGER = Path("workflow/current/workflow_ledger.md")
REL_MANIFEST = Path("artifacts/current_run/workflow_manifest.json")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise RuntimeError(f"expected JSON object: {path}")
    return value


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, indent=2, sort_keys=False, ensure_ascii=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    os.replace(tmp, path)


def atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="ascii", errors="strict", newline="\n")
    os.replace(tmp, path)


def validate_01d(repo: Path) -> dict[str, Any]:
    summary_path = repo / REL_SUMMARY
    rows_path = repo / REL_ROWS

    for path in (summary_path, rows_path):
        if not path.is_file():
            raise RuntimeError(f"required 01D artifact missing: {path}")

    s = read_json(summary_path)
    blockers: list[str] = []

    if s.get("is_ready") is not True:
        blockers.append(f"is_ready={s.get('is_ready')!r}")
    if s.get("decision") != DECISION:
        blockers.append(f"decision={s.get('decision')!r}")

    checks = [
        ("output_rows", s.get("output_row_count"), EXPECTED["output_rows"]),
        ("symbols", s.get("symbol_count"), EXPECTED["symbols"]),
        ("dates", s.get("date_count"), EXPECTED["dates"]),
        ("date_range", s.get("date_range"),
         [EXPECTED["minimum_date"], EXPECTED["maximum_date"]]),
        ("missing_regime_pairs", s.get("missing_regime_candidate_count"),
         EXPECTED["missing_regime_pairs"]),
        ("missing_asset_pairs", s.get("missing_asset_candidate_count"),
         EXPECTED["missing_asset_pairs"]),
        ("missing_option_pairs", s.get("missing_option_candidate_count"),
         EXPECTED["missing_option_pairs"]),
        ("duplicate_symbol_date", s.get("duplicate_symbol_date_count"),
         EXPECTED["duplicate_symbol_date"]),
        ("gldm_present", s.get("gldm_present"), EXPECTED["gldm_present"]),
    ]

    for label, actual, expected in checks:
        if actual != expected:
            blockers.append(f"{label}:{actual!r}!={expected!r}")

    rows_sha = sha256_file(rows_path)
    if s.get("rows_sha256") != rows_sha:
        blockers.append("rows_sha256_mismatch")

    if not s.get("source_fingerprint"):
        blockers.append("source_fingerprint_missing")

    if blockers:
        raise RuntimeError(
            "01D physical acceptance gate failed:\n  " + "\n  ".join(blockers)
        )

    return {
        "stage_id": "01D",
        "name": "unified_state_feature_history",
        "state": "accepted",
        "status": "accepted",
        "decision": DECISION,
        "runtime_version": str(s.get("version") or "1.0.54"),
        "output_row_count": EXPECTED["output_rows"],
        "symbol_count": EXPECTED["symbols"],
        "date_count": EXPECTED["dates"],
        "date_range": [EXPECTED["minimum_date"], EXPECTED["maximum_date"]],
        "missing_regime_candidate_count": EXPECTED["missing_regime_pairs"],
        "missing_asset_candidate_count": EXPECTED["missing_asset_pairs"],
        "missing_option_candidate_count": EXPECTED["missing_option_pairs"],
        "duplicate_symbol_date_key_count": 0,
        "gldm_present": False,
        "rows_output": str(REL_ROWS).replace("/", "\\"),
        "rows_sha256": rows_sha,
        "summary": str(REL_SUMMARY).replace("/", "\\"),
        "source_fingerprint": s["source_fingerprint"],
        "date_mode": s.get("date_mode"),
        "symbol_universe": s.get("symbol_universe"),
        "downstream": "02",
    }


def mutate_stage_objects(node: Any, evidence: dict[str, Any]) -> int:
    changed = 0

    if isinstance(node, dict):
        stage_id = str(node.get("stage_id") or "").upper()

        if stage_id == "01D":
            node["state"] = "accepted"
            if "status" in node:
                node["status"] = "accepted"
            node["decision"] = DECISION
            node["output"] = evidence["rows_output"]
            node["summary"] = evidence["summary"]
            node["row_count"] = evidence["output_row_count"]
            node["symbol_count"] = evidence["symbol_count"]
            node["date_count"] = evidence["date_count"]
            node["date_range"] = evidence["date_range"]
            node["duplicate_symbol_date_key_count"] = 0
            node["blocker_count"] = 0
            node["downstream"] = "02"
            changed += 1

        elif stage_id == "02":
            node["state"] = "next"
            if "status" in node:
                node["status"] = "next"
            if "waiting_inputs" in node:
                node["waiting_inputs"] = []
            ready = node.get("ready_inputs")
            if isinstance(ready, list) and ACCEPTED_THROUGH not in ready:
                ready.append(ACCEPTED_THROUGH)
            changed += 1

        for value in list(node.values()):
            changed += mutate_stage_objects(value, evidence)

    elif isinstance(node, list):
        for value in node:
            changed += mutate_stage_objects(value, evidence)

    return changed


def replace_gate_values(node: Any) -> int:
    changed = 0

    if isinstance(node, dict):
        for key, value in list(node.items()):
            lk = str(key).lower()

            if lk == "next_gate" and isinstance(value, str):
                if "01D" in value.upper() or "02_FORECAST" in value.upper():
                    if value != NEXT_GATE:
                        node[key] = NEXT_GATE
                        changed += 1

            elif lk == "accepted_through" and isinstance(value, str):
                if value in {
                    "01C_historical_option_state",
                    ACCEPTED_THROUGH,
                }:
                    if value != ACCEPTED_THROUGH:
                        node[key] = ACCEPTED_THROUGH
                        changed += 1

            changed += replace_gate_values(node[key])

    elif isinstance(node, list):
        for value in node:
            changed += replace_gate_values(value)

    return changed


def update_contract(
    contract: dict[str, Any],
    evidence: dict[str, Any],
    updated: str,
) -> dict[str, Any]:
    serialized = json.dumps(contract, sort_keys=True)

    pre01d = (
        "RUN_01D_UNIFIED_STATE_FEATURE_HISTORY" in serialized
        or "01C_historical_option_state" in serialized
        or '"stage_id": "01D"' in serialized
    )
    already_done = (
        ACCEPTED_THROUGH in serialized
        and NEXT_GATE in serialized
    )

    if not (pre01d or already_done):
        raise RuntimeError(
            "workflow_contract.json does not expose expected 01D workflow state"
        )

    mutate_stage_objects(contract, evidence)
    replace_gate_values(contract)

    accepted = contract.setdefault("accepted", {})
    if isinstance(accepted, dict):
        accepted["unified_state_feature_history"] = evidence

    active = contract.setdefault("active_workflow", {})
    if isinstance(active, dict):
        active["accepted_through"] = ACCEPTED_THROUGH
        active["coverage_through"] = "2026-08-27"
        active["decision"] = DECISION
        active["next_gate"] = NEXT_GATE
        active["updated_utc"] = updated

    contract["updated_utc"] = updated
    return contract


def update_manifest(
    manifest: dict[str, Any],
    evidence: dict[str, Any],
    updated: str,
) -> dict[str, Any]:
    mutate_stage_objects(manifest, evidence)
    replace_gate_values(manifest)

    active = manifest.setdefault("active_workflow", {})
    if not isinstance(active, dict):
        raise RuntimeError("workflow_manifest.json active_workflow is not an object")

    active["accepted_through"] = ACCEPTED_THROUGH
    active["coverage_through"] = "2026-08-27"
    active["decision"] = DECISION
    active["next_gate"] = NEXT_GATE
    active["updated_utc"] = updated

    accepted = active.setdefault("accepted", {})
    if isinstance(accepted, dict):
        accepted["01D_unified_state_feature_history"] = {
            "decision": DECISION,
            "status": "accepted",
            "output_row_count": evidence["output_row_count"],
            "symbol_count": evidence["symbol_count"],
            "date_count": evidence["date_count"],
            "date_range": evidence["date_range"],
            "missing_regime_candidate_count": evidence[
                "missing_regime_candidate_count"
            ],
            "missing_asset_candidate_count": evidence[
                "missing_asset_candidate_count"
            ],
            "missing_option_candidate_count": evidence[
                "missing_option_candidate_count"
            ],
            "rows_output": evidence["rows_output"],
            "rows_sha256": evidence["rows_sha256"],
            "summary": evidence["summary"],
            "source_fingerprint": evidence["source_fingerprint"],
        }

    manifest["updated_utc"] = updated
    return manifest


LEDGER_BEGIN = "<!-- SIGNALFORGE_ACTIVE_WORKFLOW_STATUS_BEGIN -->"
LEDGER_END = "<!-- SIGNALFORGE_ACTIVE_WORKFLOW_STATUS_END -->"


def update_ledger(
    original: str,
    evidence: dict[str, Any],
    updated: str,
) -> str:
    pattern = re.compile(
        re.escape(LEDGER_BEGIN) + r".*?" + re.escape(LEDGER_END) + r"\n*",
        flags=re.DOTALL,
    )
    cleaned = pattern.sub("", original)

    block = f"""{LEDGER_BEGIN}
## Active Workflow Status

```text
coverage    : through 2026-08-27
accepted    : through 01D Unified State Feature History
next gate   : {NEXT_GATE}
```

### Stage status

- 01A FRED Weekly State: ACCEPTED
- 01B1 Current Asset Behavior: ACCEPTED
- 01B2 Full-Calendar Regime Date Map: ACCEPTED
- 01B3 Historical Asset Behavior: ACCEPTED
- 01C Historical Option State: ACCEPTED
- 01D Unified State Feature History: ACCEPTED ({DECISION})
- 02 Forecast frozen v1.4.8: NEXT
- 03 Opportunity v1.5.19: WAITING
- 04 Strategy-family eligibility: WAITING
- 05 Construction: WAITING
- 06 Outcomes: WAITING
- 07 Expectancy: WAITING
- 08 Ranking / selection / portfolio: WAITING

### 01D accepted evidence

- Output rows: {evidence["output_row_count"]:,}
- Symbols: {evidence["symbol_count"]}
- Dates: {evidence["date_count"]:,}
- Date range: {evidence["date_range"][0]} .. {evidence["date_range"][1]}
- Missing regime pairs: {evidence["missing_regime_candidate_count"]:,}
- Missing asset pairs: {evidence["missing_asset_candidate_count"]:,}
- Missing option pairs: {evidence["missing_option_candidate_count"]:,}
- Duplicate symbol/date keys: 0
- GLDM present: false
- Output: `{evidence["rows_output"]}`
- Summary: `{evidence["summary"]}`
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
    p = argparse.ArgumentParser(
        description="Accept 01D into all three current workflow tracker surfaces."
    )
    p.add_argument("--repo", type=Path, required=True)
    args = p.parse_args()

    repo = args.repo.resolve()

    paths = {
        "contract": repo / REL_CONTRACT,
        "ledger": repo / REL_LEDGER,
        "manifest": repo / REL_MANIFEST,
    }
    for name, path in paths.items():
        if not path.is_file():
            raise RuntimeError(
                f"required tracker surface missing ({name}): {path}"
            )

    print("\n--- accept 01D into current workflow tracker v1.0.55 ---")
    print(f"repository root: {repo}")
    print(f"01D summary:     {repo / REL_SUMMARY}")
    print("tracker surfaces:")
    for path in paths.values():
        print(f"  {path}")

    evidence = validate_01d(repo)

    print("\n--- physical 01D gate ---")
    print(f"decision:              {evidence['decision']}")
    print(f"output rows:           {evidence['output_row_count']:,}")
    print(f"symbols:               {evidence['symbol_count']}")
    print(f"dates:                 {evidence['date_count']:,}")
    print(
        f"date range:            "
        f"{evidence['date_range'][0]} .. {evidence['date_range'][1]}"
    )
    print(
        f"missing option pairs:  "
        f"{evidence['missing_option_candidate_count']:,}"
    )
    print(
        f"duplicate symbol/date: "
        f"{evidence['duplicate_symbol_date_key_count']}"
    )
    print(f"GLDM present:          {evidence['gldm_present']}")

    updated = utc_now()

    contract = update_contract(read_json(paths["contract"]), evidence, updated)
    manifest = update_manifest(read_json(paths["manifest"]), evidence, updated)
    ledger = update_ledger(
        paths["ledger"].read_text(encoding="utf-8-sig"),
        evidence,
        updated,
    )

    atomic_write_json(paths["contract"], contract)
    atomic_write_text(paths["ledger"], ledger)
    atomic_write_json(paths["manifest"], manifest)

    # Read-back verification.
    contract2 = read_json(paths["contract"])
    manifest2 = read_json(paths["manifest"])
    ledger2 = paths["ledger"].read_text(encoding="ascii")

    blockers: list[str] = []
    for label, blob in (
        ("contract", json.dumps(contract2, sort_keys=True)),
        ("manifest", json.dumps(manifest2, sort_keys=True)),
    ):
        if DECISION not in blob:
            blockers.append(f"{label}_missing_01D_decision")
        if NEXT_GATE not in blob:
            blockers.append(f"{label}_missing_02_next_gate")
        if ACCEPTED_THROUGH not in blob:
            blockers.append(f"{label}_missing_accepted_through_01D")

    if LEDGER_BEGIN not in ledger2 or LEDGER_END not in ledger2:
        blockers.append("ledger_managed_block_missing")
    if "01D Unified State Feature History: ACCEPTED" not in ledger2:
        blockers.append("ledger_01D_not_accepted")
    if "02 Forecast frozen v1.4.8: NEXT" not in ledger2:
        blockers.append("ledger_02_not_next")
    if f"next gate   : {NEXT_GATE}" not in ledger2:
        blockers.append("ledger_next_gate_wrong")

    if blockers:
        raise RuntimeError(
            "tracker read-back verification failed:\n  " + "\n  ".join(blockers)
        )

    print("\n--- tracker acceptance compact ---")
    print("01D:             ACCEPTED")
    print("02 Forecast:     NEXT")
    print(f"accepted through:{ACCEPTED_THROUGH}")
    print(f"next gate:       {NEXT_GATE}")
    print("contract:        updated")
    print("ledger:          updated")
    print("manifest:        updated")
    print("decision:        WORKFLOW_TRACKER_ADVANCED_THROUGH_01D")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
