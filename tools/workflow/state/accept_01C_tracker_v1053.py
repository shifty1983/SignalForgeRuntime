from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VERSION = "1.0.53"
DECISION = "HISTORICAL_OPTION_STATE_READY"
NEXT_GATE = "RUN_01D_UNIFIED_STATE_FEATURE_HISTORY"
ACCEPTED_THROUGH = "01C_historical_option_state"

EXPECTED = {
    "selected_shards": 4246,
    "output_rows": 250239,
    "symbols": 193,
    "dates": 1317,
    "minimum_date": "2021-06-01",
    "maximum_date": "2026-08-27",
    "duplicate_symbol_date": 0,
    "gldm_present": False,
    "quote_rows": 182504963,
    "quote_without_greeks": 85,
    "quote_without_oi": 2342984,
    "greek_only_rows_excluded": 915,
    "oi_only_rows_excluded": 40776,
}

REL_SUMMARY = Path("artifacts/current_run/01_state/option_behavior/refresh_summary.json")
REL_ENRICHED = Path(
    "artifacts/current_run/01_state/option_behavior/"
    "signalforge_historical_option_behavior_state_enriched.jsonl"
)
REL_LEGACY = Path(
    "artifacts/current_run/01_state/option_behavior/"
    "signalforge_historical_option_behavior_state.jsonl"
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


def get_nested(d: dict[str, Any], *keys: str) -> Any:
    cur: Any = d
    for key in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return cur


def validate_01c(repo: Path) -> dict[str, Any]:
    summary_path = repo / REL_SUMMARY
    enriched_path = repo / REL_ENRICHED
    legacy_path = repo / REL_LEGACY

    for path in (summary_path, enriched_path, legacy_path):
        if not path.is_file():
            raise RuntimeError(f"required 01C artifact missing: {path}")

    s = read_json(summary_path)

    blockers: list[str] = []

    if s.get("is_ready") is not True:
        blockers.append(f"is_ready={s.get('is_ready')!r}")
    if s.get("decision") != DECISION:
        blockers.append(f"decision={s.get('decision')!r}")

    if int(s.get("blocker_count") or 0) != 0:
        blockers.append(f"blocker_count={s.get('blocker_count')!r}")

    inventory = s.get("inventory") or {}

    # The 01C runtime stores selected_shard_count under inventory, while
    # completed_shard_count is top-level.  v1.0.52 incorrectly expected both
    # values at top level.
    selected_shard_count = inventory.get("selected_shard_count")
    completed_shard_count = s.get("completed_shard_count")

    if int(selected_shard_count or 0) != EXPECTED["selected_shards"]:
        blockers.append(
            f"selected_shard_count={selected_shard_count!r}"
        )
    if int(completed_shard_count or 0) != EXPECTED["selected_shards"]:
        blockers.append(
            f"completed_shard_count={completed_shard_count!r}"
        )

    outputs = s.get("outputs") or {}
    recon = s.get("reconciliation_totals") or {}

    checks = [
        ("output_rows", outputs.get("output_row_count"), EXPECTED["output_rows"]),
        ("symbols", outputs.get("symbol_count"), EXPECTED["symbols"]),
        ("dates", outputs.get("date_count"), EXPECTED["dates"]),
        ("minimum_date", outputs.get("minimum_date"), EXPECTED["minimum_date"]),
        ("maximum_date", outputs.get("maximum_date"), EXPECTED["maximum_date"]),
        (
            "duplicate_symbol_date",
            outputs.get("duplicate_symbol_date_count"),
            EXPECTED["duplicate_symbol_date"],
        ),
        ("gldm_present", outputs.get("gldm_present"), EXPECTED["gldm_present"]),
        ("quote_rows", recon.get("quote_rows"), EXPECTED["quote_rows"]),
        (
            "quote_without_greeks",
            recon.get("quote_without_greek"),
            EXPECTED["quote_without_greeks"],
        ),
        (
            "quote_without_oi",
            recon.get("quote_without_oi"),
            EXPECTED["quote_without_oi"],
        ),
        (
            "greek_only_rows_excluded",
            recon.get("greek_only_rows"),
            EXPECTED["greek_only_rows_excluded"],
        ),
        (
            "oi_only_rows_excluded",
            recon.get("oi_only_rows"),
            EXPECTED["oi_only_rows_excluded"],
        ),
    ]

    for label, actual, expected in checks:
        if actual != expected:
            blockers.append(f"{label}:{actual!r}!={expected!r}")

    enriched_sha = sha256_file(enriched_path)
    legacy_sha = sha256_file(legacy_path)

    if outputs.get("enriched_output_sha256") != enriched_sha:
        blockers.append("enriched_output_sha256_mismatch")
    if outputs.get("legacy_output_sha256") != legacy_sha:
        blockers.append("legacy_output_sha256_mismatch")

    if blockers:
        raise RuntimeError(
            "01C physical acceptance gate failed:\n  " + "\n  ".join(blockers)
        )

    return {
        "stage_id": "01C",
        "name": "historical_option_state",
        "state": "accepted",
        "status": "accepted",
        "decision": DECISION,
        "runtime_version": str(s.get("version") or "1.0.51"),
        "producer": (
            "signalforge.engines.options_behavior.option_behavior_state."
            "build_signalforge_option_behavior_state"
        ),
        "mode": "historical_replay",
        "source_authority": (
            "data\\canonical\\signalforge_pipeline\\00_qc_source_root\\"
            "source_normalized\\options_data\\"
            "thetadata_option_normalized_authority_v1576"
        ),
        "source_contract": {
            "quote_population_authority": True,
            "greek_quote_fallback": False,
            "row_count_authority": "receipt_retained_normalized_rows",
            "join_key": [
                "symbol",
                "observation_date",
                "expiration",
                "strike",
                "right",
            ],
        },
        "selected_shard_count": EXPECTED["selected_shards"],
        "completed_shard_count": EXPECTED["selected_shards"],
        "reused_shard_count": int(s.get("reused_shard_count") or 0),
        "executed_shard_count": int(s.get("executed_shard_count") or 0),
        "output_row_count": EXPECTED["output_rows"],
        "symbol_count": EXPECTED["symbols"],
        "date_count": EXPECTED["dates"],
        "date_range": [EXPECTED["minimum_date"], EXPECTED["maximum_date"]],
        "duplicate_symbol_date_key_count": 0,
        "gldm_present": False,
        "quote_row_count": EXPECTED["quote_rows"],
        "quote_without_greek_count": EXPECTED["quote_without_greeks"],
        "quote_without_oi_count": EXPECTED["quote_without_oi"],
        "greek_only_rows_excluded": EXPECTED["greek_only_rows_excluded"],
        "oi_only_rows_excluded": EXPECTED["oi_only_rows_excluded"],
        "legacy_output": str(REL_LEGACY).replace("/", "\\"),
        "legacy_sha256": legacy_sha,
        "enriched_output": str(REL_ENRICHED).replace("/", "\\"),
        "enriched_sha256": enriched_sha,
        "summary": str(REL_SUMMARY).replace("/", "\\"),
        "downstream": "01D",
    }


def mutate_stage_objects(node: Any, evidence: dict[str, Any]) -> int:
    """Update stage objects without replacing the existing tracker schema."""
    changed = 0

    if isinstance(node, dict):
        stage_id = str(node.get("stage_id") or "").upper()
        if stage_id == "01C":
            node["state"] = "accepted"
            if "status" in node:
                node["status"] = "accepted"
            node["decision"] = DECISION
            node["output"] = evidence["legacy_output"]
            node["enriched_output"] = evidence["enriched_output"]
            node["summary"] = evidence["summary"]
            node["row_count"] = evidence["output_row_count"]
            node["symbol_count"] = evidence["symbol_count"]
            node["date_count"] = evidence["date_count"]
            node["date_range"] = evidence["date_range"]
            node["duplicate_symbol_date_key_count"] = 0
            node["blocker_count"] = 0
            node["downstream"] = "01D"
            changed += 1

        elif stage_id == "01D":
            node["state"] = "next"
            if "status" in node:
                node["status"] = "next"
            if "waiting_inputs" in node:
                node["waiting_inputs"] = []
            ready = node.get("ready_inputs")
            if isinstance(ready, list) and "01C_historical_option_state" not in ready:
                ready.append("01C_historical_option_state")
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
                if "01C" in value.upper() or value == NEXT_GATE:
                    if value != NEXT_GATE:
                        node[key] = NEXT_GATE
                        changed += 1

            elif lk == "accepted_through" and isinstance(value, str):
                if value in {
                    "01B3_historical_asset_behavior",
                    ACCEPTED_THROUGH,
                }:
                    if value != ACCEPTED_THROUGH:
                        node[key] = ACCEPTED_THROUGH
                        changed += 1

            elif lk == "coverage_through" and value in {"2026-08-27", None}:
                node[key] = "2026-08-27"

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
    # Require evidence that this is the current workflow, not an unrelated file.
    serialized = json.dumps(contract, sort_keys=True)
    already_done = (
        ACCEPTED_THROUGH in serialized
        and NEXT_GATE in serialized
    )
    pre01c = (
        "RUN_01C_HISTORICAL_OPTION_STATE" in serialized
        or "01B3_historical_asset_behavior" in serialized
        or '"stage_id": "01C"' in serialized
    )
    if not (already_done or pre01c):
        raise RuntimeError(
            "workflow_contract.json does not expose the expected pre-01C "
            "or already-accepted 01C workflow state"
        )

    mutate_stage_objects(contract, evidence)
    replace_gate_values(contract)

    contract.setdefault("accepted", {})
    if isinstance(contract["accepted"], dict):
        contract["accepted"]["historical_option_state"] = evidence

    # Keep explicit active workflow state even if the older schema stores it
    # elsewhere. This is additive and does not discard prior contract content.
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
        accepted["01C_historical_option_state"] = {
            "decision": DECISION,
            "status": "accepted",
            "output_row_count": evidence["output_row_count"],
            "symbol_count": evidence["symbol_count"],
            "date_count": evidence["date_count"],
            "date_range": evidence["date_range"],
            "summary": evidence["summary"],
            "legacy_output": evidence["legacy_output"],
            "legacy_sha256": evidence["legacy_sha256"],
            "enriched_output": evidence["enriched_output"],
            "enriched_sha256": evidence["enriched_sha256"],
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
    # Remove a prior managed status block if one exists.
    pattern = re.compile(
        re.escape(LEDGER_BEGIN) + r".*?" + re.escape(LEDGER_END) + r"\n*",
        flags=re.DOTALL,
    )
    cleaned = pattern.sub("", original)

    block = f"""{LEDGER_BEGIN}
## Active Workflow Status

```text
coverage    : through 2026-08-27
accepted    : through 01C Historical Option State
next gate   : {NEXT_GATE}
```

### Stage status

- 01A FRED Weekly State: ACCEPTED
- 01B1 Current Asset Behavior: ACCEPTED
- 01B2 Full-Calendar Regime Date Map: ACCEPTED
- 01B3 Historical Asset Behavior: ACCEPTED
- 01C Historical Option State: ACCEPTED ({DECISION})
- 01D Unified State Feature History: NEXT
- 02 Forecast frozen v1.4.8: WAITING
- 03 Opportunity v1.5.19: WAITING
- 04 Strategy-family eligibility: WAITING
- 05 Construction: WAITING
- 06 Outcomes: WAITING
- 07 Expectancy: WAITING
- 08 Ranking / selection / portfolio: WAITING

### 01C accepted evidence

- Output rows: {evidence["output_row_count"]:,}
- Symbols: {evidence["symbol_count"]}
- Dates: {evidence["date_count"]:,}
- Date range: {evidence["date_range"][0]} .. {evidence["date_range"][1]}
- Source quote rows: {evidence["quote_row_count"]:,}
- Quote rows without Greeks: {evidence["quote_without_greek_count"]:,}
- Quote rows without OI: {evidence["quote_without_oi_count"]:,}
- Greek-only rows excluded: {evidence["greek_only_rows_excluded"]:,}
- OI-only rows excluded: {evidence["oi_only_rows_excluded"]:,}
- Duplicate symbol/date keys: 0
- GLDM present: false
- Legacy output: `{evidence["legacy_output"]}`
- Enriched output: `{evidence["enriched_output"]}`
- Summary: `{evidence["summary"]}`
- Tracker update: {updated}

The managed block above is the active structural workflow state. Older narrative
below may describe superseded checkpoints and is retained only as historical
workflow context.

{LEDGER_END}

"""

    # Put the managed status directly after the first title when possible.
    lines = cleaned.splitlines(keepends=True)
    if lines and lines[0].startswith("#"):
        return lines[0].rstrip("\r\n") + "\n\n" + block + "".join(lines[1:]).lstrip("\r\n")
    return block + cleaned.lstrip("\r\n")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Accept 01C into all three current workflow tracker surfaces.")
    p.add_argument("--repo", type=Path, required=True)
    return p.parse_args()


def main() -> int:
    args = parse_args()
    repo = args.repo.resolve()

    paths = {
        "contract": repo / REL_CONTRACT,
        "ledger": repo / REL_LEDGER,
        "manifest": repo / REL_MANIFEST,
    }
    for name, path in paths.items():
        if not path.is_file():
            raise RuntimeError(f"required tracker surface missing ({name}): {path}")

    print("\n--- accept 01C into current workflow tracker v1.0.53 ---")
    print(f"repository root: {repo}")
    print(f"01C summary:     {repo / REL_SUMMARY}")
    print("tracker surfaces:")
    for path in paths.values():
        print(f"  {path}")

    evidence = validate_01c(repo)
    print("\n--- physical 01C gate ---")
    print(f"decision:              {evidence['decision']}")
    print(f"output rows:           {evidence['output_row_count']:,}")
    print(f"symbols:               {evidence['symbol_count']}")
    print(f"dates:                 {evidence['date_count']:,}")
    print(f"date range:            {evidence['date_range'][0]} .. {evidence['date_range'][1]}")
    print(f"quote rows:            {evidence['quote_row_count']:,}")
    print(f"duplicate symbol/date: {evidence['duplicate_symbol_date_key_count']}")
    print(f"GLDM present:          {evidence['gldm_present']}")

    updated = utc_now()

    contract = update_contract(read_json(paths["contract"]), evidence, updated)
    manifest = update_manifest(read_json(paths["manifest"]), evidence, updated)
    ledger = update_ledger(
        paths["ledger"].read_text(encoding="utf-8-sig"),
        evidence,
        updated,
    )

    # Mutate only after every gate and in-memory transformation succeeds.
    atomic_write_json(paths["contract"], contract)
    atomic_write_text(paths["ledger"], ledger)
    atomic_write_json(paths["manifest"], manifest)

    # Read-back verification.
    contract2 = read_json(paths["contract"])
    manifest2 = read_json(paths["manifest"])
    ledger2 = paths["ledger"].read_text(encoding="ascii")

    blockers: list[str] = []

    contract_blob = json.dumps(contract2, sort_keys=True)
    manifest_blob = json.dumps(manifest2, sort_keys=True)

    for label, blob in (("contract", contract_blob), ("manifest", manifest_blob)):
        if DECISION not in blob:
            blockers.append(f"{label}_missing_01C_decision")
        if NEXT_GATE not in blob:
            blockers.append(f"{label}_missing_01D_next_gate")
        if ACCEPTED_THROUGH not in blob:
            blockers.append(f"{label}_missing_accepted_through_01C")

    if LEDGER_BEGIN not in ledger2 or LEDGER_END not in ledger2:
        blockers.append("ledger_managed_block_missing")
    if "01C Historical Option State: ACCEPTED" not in ledger2:
        blockers.append("ledger_01C_not_accepted")
    if "01D Unified State Feature History: NEXT" not in ledger2:
        blockers.append("ledger_01D_not_next")
    if f"next gate   : {NEXT_GATE}" not in ledger2:
        blockers.append("ledger_next_gate_wrong")

    if blockers:
        raise RuntimeError(
            "tracker read-back verification failed:\n  " + "\n  ".join(blockers)
        )

    print("\n--- tracker acceptance compact ---")
    print("01C:             ACCEPTED")
    print("01D:             NEXT")
    print(f"accepted through:{ACCEPTED_THROUGH}")
    print(f"next gate:       {NEXT_GATE}")
    print("contract:        updated")
    print("ledger:          updated")
    print("manifest:        updated")
    print("decision:        WORKFLOW_TRACKER_ADVANCED_THROUGH_01C")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
