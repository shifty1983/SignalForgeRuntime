from __future__ import annotations
import argparse, hashlib, json, os, re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

STAGE_DECISION = "OPPORTUNITY_V1519_READY"
ACCEPTED_THROUGH = "03_opportunity_v1519"
NEXT_GATE = "RUN_04_STRATEGY_FAMILY_ELIGIBILITY"

REL_STAGE_SUMMARY = Path("artifacts/current_run/03_opportunity/opportunity_stage_summary.json")
REL_CONTRACT = Path("workflow/current/workflow_contract.json")
REL_LEDGER = Path("workflow/current/workflow_ledger.md")
REL_MANIFEST = Path("artifacts/current_run/workflow_manifest.json")

def utc_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

def read_json(path):
    obj = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(obj, dict):
        raise RuntimeError(f"expected object: {path}")
    return obj

def sha256_file(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()

def atomic_json(path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=True) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)

def atomic_text(path, text):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="ascii", newline="\n")
    os.replace(tmp, path)

def validate(repo):
    s = read_json(repo / REL_STAGE_SUMMARY)
    blockers = []
    out = s.get("output") or {}

    expected = [
        ("is_ready", s.get("is_ready"), True),
        ("decision", s.get("decision"), STAGE_DECISION),
        ("decision_date", s.get("decision_date"), "2026-08-27"),
        ("engine_version", s.get("engine_version"), "1.5.19"),
        ("row_count", out.get("row_count"), 965),
        ("symbol_count", out.get("symbol_count"), 193),
        ("horizon_count", out.get("horizon_count"), 5),
        ("horizons", out.get("horizons"), [5,10,20,40,60]),
        ("duplicate_symbol_horizon_count", out.get("duplicate_symbol_horizon_count"), 0),
        ("formula_failure_count", s.get("formula_failure_count"), 0),
    ]
    for label, actual, wanted in expected:
        if actual != wanted:
            blockers.append(f"{label}:{actual!r}!={wanted!r}")

    inv = s.get("invariant_failure_counts")
    inv_total = sum(int(v) for v in inv.values()) if isinstance(inv, Mapping) else -1
    if inv_total != 0:
        blockers.append(f"invariant_failure_count:{inv_total}!=0")

    unset = s.get("unset_field_counts") or {}
    for field in ("score","convexity_preference","timing_urgency","tail_asymmetry"):
        if unset.get(field) != 965:
            blockers.append(f"unset.{field}:{unset.get(field)!r}!=965")

    for field in (
        "strategy_selection_used",
        "strategy_family_logic_used",
        "historical_expectancy_filter_used",
        "hard_thresholds_used",
        "tracker_mutated",
    ):
        if s.get(field) is not False:
            blockers.append(f"{field}_must_be_false")

    output_path = Path(str(out.get("path") or ""))
    if not output_path.is_file():
        blockers.append(f"output_missing:{output_path}")
        actual_sha = None
    else:
        actual_sha = sha256_file(output_path)
        if actual_sha != out.get("sha256"):
            blockers.append("output_sha256_mismatch")

    if blockers:
        raise RuntimeError("Stage 03 physical gate failed:\n  " + "\n  ".join(blockers))

    return {
        "stage_id": "03",
        "name": "opportunity_v1_5_19",
        "state": "accepted",
        "status": "accepted",
        "decision": STAGE_DECISION,
        "decision_date": "2026-08-27",
        "row_count": 965,
        "symbol_count": 193,
        "horizon_count": 5,
        "horizons": [5,10,20,40,60],
        "output_path": str(output_path),
        "output_sha256": actual_sha,
        "stage_summary": str(REL_STAGE_SUMMARY).replace("/", "\\"),
    }

def mutate_stage_objects(node, evidence):
    if isinstance(node, dict):
        sid = str(node.get("stage_id") or "").upper()
        if sid == "03":
            node["state"] = "accepted"
            if "status" in node: node["status"] = "accepted"
            node["decision"] = STAGE_DECISION
            node["decision_date"] = "2026-08-27"
            node["blocker_count"] = 0
            node["downstream"] = "04"
            node["summary"] = evidence["stage_summary"]
        elif sid == "04":
            node["state"] = "next"
            if "status" in node: node["status"] = "next"
            if "waiting_inputs" in node: node["waiting_inputs"] = []
        for v in list(node.values()):
            mutate_stage_objects(v, evidence)
    elif isinstance(node, list):
        for v in node:
            mutate_stage_objects(v, evidence)

def replace_flow_values(node):
    if isinstance(node, dict):
        for k, v in list(node.items()):
            lk = str(k).lower()
            if lk == "next_gate" and isinstance(v, str):
                if "03_OPPORTUNITY" in v.upper() or "04_STRATEGY" in v.upper():
                    node[k] = NEXT_GATE
            elif lk == "accepted_through" and isinstance(v, str):
                if v in ("02_forecast_frozen_v148", ACCEPTED_THROUGH):
                    node[k] = ACCEPTED_THROUGH
            replace_flow_values(node[k])
    elif isinstance(node, list):
        for v in node:
            replace_flow_values(v)

def update_json_surface(obj, evidence, updated, manifest=False):
    mutate_stage_objects(obj, evidence)
    replace_flow_values(obj)
    active = obj.setdefault("active_workflow", {})
    if isinstance(active, dict):
        active["accepted_through"] = ACCEPTED_THROUGH
        active["coverage_through"] = "2026-08-27"
        active["decision"] = STAGE_DECISION
        active["next_gate"] = NEXT_GATE
        active["updated_utc"] = updated
        accepted = active.setdefault("accepted", {})
        if manifest and isinstance(accepted, dict):
            accepted["03_opportunity_v1519"] = evidence
    accepted_top = obj.setdefault("accepted", {})
    if not manifest and isinstance(accepted_top, dict):
        accepted_top["opportunity_v1519"] = evidence
    obj["updated_utc"] = updated
    return obj

BEGIN = "<!-- SIGNALFORGE_ACTIVE_WORKFLOW_STATUS_BEGIN -->"
END = "<!-- SIGNALFORGE_ACTIVE_WORKFLOW_STATUS_END -->"

def update_ledger(original, evidence, updated):
    cleaned = re.sub(re.escape(BEGIN)+r".*?"+re.escape(END)+r"\n*", "", original, flags=re.DOTALL)
    block = f"""{BEGIN}
## Active Workflow Status

```text
coverage    : through 2026-08-27
accepted    : through 03 Opportunity v1.5.19
next gate   : {NEXT_GATE}
```

### Stage status

- 01A FRED Weekly State: ACCEPTED
- 01B1 Current Asset Behavior: ACCEPTED
- 01B2 Full-Calendar Regime Date Map: ACCEPTED
- 01B3 Historical Asset Behavior: ACCEPTED
- 01C Historical Option State: ACCEPTED
- 01D Unified State Feature History: ACCEPTED
- 02 Forecast frozen v1.4.8: ACCEPTED
- 03 Opportunity v1.5.19: ACCEPTED ({STAGE_DECISION})
- 04 Strategy-family eligibility: NEXT
- 05 Construction: WAITING
- 06 Outcomes: WAITING
- 07 Expectancy: WAITING
- 08 Ranking / selection / portfolio: WAITING

### 03 accepted evidence

- Decision date: 2026-08-27
- Opportunity rows: 965
- Symbols: 193
- Horizons: 5 (5,10,20,40,60)
- Duplicate symbol/horizon keys: 0
- Formula failures: 0
- Invariant failures: 0
- Score policy: unset
- Strategy-family logic used: false
- Historical expectancy filter used: false
- Hard thresholds used: false
- Output: `{evidence["output_path"]}`
- Stage summary: `{evidence["stage_summary"]}`
- Tracker update: {updated}

The managed block above is the active structural workflow state. Older narrative
below is retained only as historical workflow context.

{END}

"""
    lines = cleaned.splitlines(keepends=True)
    if lines and lines[0].startswith("#"):
        return lines[0].rstrip("\r\n") + "\n\n" + block + "".join(lines[1:]).lstrip("\r\n")
    return block + cleaned.lstrip("\r\n")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", type=Path, required=True)
    args = ap.parse_args()
    repo = args.repo.resolve()

    contract = repo / REL_CONTRACT
    ledger = repo / REL_LEDGER
    manifest = repo / REL_MANIFEST
    for p in (contract, ledger, manifest):
        if not p.is_file():
            raise RuntimeError(f"required tracker surface missing: {p}")

    evidence = validate(repo)

    print("\n--- physical Stage 03 gate ---")
    print("decision:                 OPPORTUNITY_V1519_READY")
    print("decision date:            2026-08-27")
    print("output rows:              965")
    print("symbols:                  193")
    print("horizons:                 5")
    print("horizon set:              [5, 10, 20, 40, 60]")
    print("duplicate symbol/horizon: 0")
    print("formula failures:         0")
    print("invariant failures:       0")
    print("score policy:             unset")

    updated = utc_now()
    c = update_json_surface(read_json(contract), evidence, updated, manifest=False)
    m = update_json_surface(read_json(manifest), evidence, updated, manifest=True)
    l = update_ledger(ledger.read_text(encoding="utf-8-sig"), evidence, updated)

    atomic_json(contract, c)
    atomic_text(ledger, l)
    atomic_json(manifest, m)

    c2 = json.dumps(read_json(contract), sort_keys=True)
    m2 = json.dumps(read_json(manifest), sort_keys=True)
    l2 = ledger.read_text(encoding="ascii")
    blockers = []
    for label, blob in (("contract", c2), ("manifest", m2)):
        if STAGE_DECISION not in blob: blockers.append(f"{label}_missing_decision")
        if ACCEPTED_THROUGH not in blob: blockers.append(f"{label}_missing_accepted_through")
        if NEXT_GATE not in blob: blockers.append(f"{label}_missing_next_gate")
    if "03 Opportunity v1.5.19: ACCEPTED" not in l2: blockers.append("ledger_03_not_accepted")
    if "04 Strategy-family eligibility: NEXT" not in l2: blockers.append("ledger_04_not_next")
    if blockers:
        raise RuntimeError("Tracker read-back failed:\n  " + "\n  ".join(blockers))

    print("\n--- tracker acceptance compact ---")
    print("03 Opportunity:  ACCEPTED")
    print("04 Eligibility:  NEXT")
    print(f"accepted through:{ACCEPTED_THROUGH}")
    print(f"next gate:       {NEXT_GATE}")
    print("contract:        updated")
    print("ledger:          updated")
    print("manifest:        updated")
    print("decision:        WORKFLOW_TRACKER_ADVANCED_THROUGH_03")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
