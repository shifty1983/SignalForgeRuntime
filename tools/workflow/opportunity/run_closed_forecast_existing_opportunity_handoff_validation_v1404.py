
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.404"

V1403_REL = Path(
    "artifacts/current_run/"
    "04_forecast_final_layer_semantic_workflow_closure_v1403/"
    "forecast_final_layer_semantic_workflow_closure_v1403.json"
)
V1398_REL = Path(
    "artifacts/current_run/"
    "04_forecast_2026_08_27_physical_output_sidecar_validation_v1398/"
    "forecast_2026_08_27_physical_output_sidecar_validation_v1398.json"
)

OPPORTUNITY_REL = Path(
    "artifacts/current_run/03_opportunity/"
    "signalforge_forecast_native_opportunity_v1519.jsonl"
)

STAGE_STATUS_REL = Path(
    "workflow/current/signalforge_current_stage_status.json"
)
WORKFLOW_DIR_REL = Path("workflow/current")

OUT_REL = Path(
    "artifacts/current_run/"
    "05_closed_forecast_existing_opportunity_handoff_validation_v1404"
)

DECISION_DATE = "2026-08-27"
EXPECTED_ROWS = 965
EXPECTED_SYMBOLS = 193
EXPECTED_HORIZONS = [5, 10, 20, 40, 60]

FORBIDDEN_KEY_FRAGMENTS = (
    "strategy_family_eligibility",
    "strategy_family",
    "eligible_strategy",
    "strategy_eligibility",
    "selected_strategy",
    "candidate_strategy",
    "construction_strategy",
    "selected_structure",
    "structure_candidate",
)

PHYSICAL_FIELDS = (
    "atm_iv_change",
    "skew_25delta_iv_change",
    "atm_term_slope_change",
)

FORECAST_DESCRIPTOR_FIELDS = (
    "implied_volatility_change",
    "skew_forecast",
    "term_structure_forecast",
)

DATE_KEYS = (
    "decision_date",
    "date",
    "as_of_date",
)
SYMBOL_KEYS = (
    "symbol",
    "ticker",
    "underlying",
)
HORIZON_KEYS = (
    "horizon_days",
    "horizon",
    "forecast_horizon",
)

OPPORTUNITY_STAGE_IDS = {
    "03_opportunity",
    "opportunity",
}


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
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        "mtime_ns": path.stat().st_mtime_ns,
    }


def nested_mappings(row: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    out = [("$", row)]
    for key, value in row.items():
        if isinstance(value, dict):
            out.append((key, value))
    return out


def bind_key_path(
    row: dict[str, Any],
    names: tuple[str, ...],
    kind: str,
) -> str | None:
    hits = []

    for prefix, mapping in nested_mappings(row):
        for key, value in mapping.items():
            if key not in names:
                continue

            path = key if prefix == "$" else f"{prefix}.{key}"

            if kind == "str" and isinstance(value, str):
                hits.append(path)
            elif kind == "int":
                try:
                    int(value)
                    hits.append(path)
                except Exception:
                    pass

    return hits[0] if len(hits) == 1 else None


def get_by_dotted(row: dict[str, Any], path: str) -> Any:
    cur: Any = row
    for part in path.split("."):
        if part == "$":
            continue
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def recursive_key_paths(
    obj: Any,
    path: tuple[Any, ...] = (),
) -> list[str]:
    out = []

    if isinstance(obj, dict):
        for key, value in obj.items():
            out.append(".".join(str(x) for x in path + (key,)))
            out.extend(
                recursive_key_paths(
                    value,
                    path + (key,),
                )
            )
    elif isinstance(obj, list):
        for index, value in enumerate(obj[:5]):
            out.extend(
                recursive_key_paths(
                    value,
                    path + (index,),
                )
            )

    return out


def collect_string_values(
    obj: Any,
    path: tuple[Any, ...] = (),
) -> list[dict[str, Any]]:
    out = []

    if isinstance(obj, dict):
        for key, value in obj.items():
            out.extend(
                collect_string_values(
                    value,
                    path + (key,),
                )
            )
    elif isinstance(obj, list):
        for index, value in enumerate(obj[:10]):
            out.extend(
                collect_string_values(
                    value,
                    path + (index,),
                )
            )
    elif isinstance(obj, str):
        out.append({
            "path": ".".join(str(x) for x in path),
            "value": obj,
        })

    return out


def parse_jsonl_keys(
    path: Path,
    *,
    expected_date: str | None = None,
) -> dict[str, Any]:
    first_row = None
    key_binding = None
    rows = 0
    matching_rows = 0
    symbols = set()
    horizons = set()
    keys = {}
    duplicates = 0
    malformed = 0
    schema_key_paths = set()
    string_samples = []
    physical_key_paths = set()
    descriptor_key_paths = set()
    forbidden_key_paths = set()

    with path.open(
        "r",
        encoding="utf-8-sig",
        errors="strict",
    ) as fh:
        for line_number, line in enumerate(fh, 1):
            raw = line.strip()
            if not raw:
                continue

            try:
                row = json.loads(raw)
            except Exception:
                malformed += 1
                continue

            if not isinstance(row, dict):
                malformed += 1
                continue

            rows += 1

            if first_row is None:
                first_row = row

            if key_binding is None:
                date_path = bind_key_path(row, DATE_KEYS, "str")
                symbol_path = bind_key_path(row, SYMBOL_KEYS, "str")
                horizon_path = bind_key_path(row, HORIZON_KEYS, "int")

                if date_path and symbol_path and horizon_path:
                    key_binding = {
                        "decision_date_path": date_path,
                        "symbol_path": symbol_path,
                        "horizon_path": horizon_path,
                    }

            for kp in recursive_key_paths(row):
                schema_key_paths.add(kp)
                low = kp.lower()

                if any(fragment in low for fragment in FORBIDDEN_KEY_FRAGMENTS):
                    forbidden_key_paths.add(kp)

                if any(
                    low.endswith(field.lower())
                    for field in PHYSICAL_FIELDS
                ):
                    physical_key_paths.add(kp)

                if any(
                    low.endswith(field.lower())
                    for field in FORECAST_DESCRIPTOR_FIELDS
                ):
                    descriptor_key_paths.add(kp)

            if len(string_samples) < 500:
                string_samples.extend(
                    collect_string_values(row)[:20]
                )

            if key_binding is None:
                continue

            decision = get_by_dotted(
                row,
                key_binding["decision_date_path"],
            )
            if not isinstance(decision, str):
                continue
            decision = decision[:10]

            if expected_date is not None and decision != expected_date:
                continue

            symbol = get_by_dotted(
                row,
                key_binding["symbol_path"],
            )
            horizon = get_by_dotted(
                row,
                key_binding["horizon_path"],
            )

            if not isinstance(symbol, str) or not symbol:
                continue

            try:
                horizon = int(horizon)
            except Exception:
                continue

            key = (symbol, decision, horizon)

            if key in keys:
                duplicates += 1
            else:
                keys[key] = line_number

            matching_rows += 1
            symbols.add(symbol)
            horizons.add(horizon)

    return {
        "path": str(path.resolve()),
        "sha256": sha256_file(path),
        "size_bytes": path.stat().st_size,
        "all_rows": rows,
        "matching_rows": matching_rows,
        "symbol_count": len(symbols),
        "horizons": sorted(horizons),
        "unique_key_count": len(keys),
        "duplicate_key_count": duplicates,
        "malformed_row_count": malformed,
        "binding": key_binding,
        "keys": keys,
        "schema_key_paths": sorted(schema_key_paths),
        "forbidden_key_paths": sorted(forbidden_key_paths),
        "physical_key_paths": sorted(physical_key_paths),
        "descriptor_key_paths": sorted(descriptor_key_paths),
        "string_samples": string_samples[:500],
        "sample_row": first_row,
    }


def bind_opportunity_stage(stage_status: dict[str, Any]) -> dict[str, Any]:
    stages = stage_status.get("stages")

    if not isinstance(stages, list):
        return {
            "is_bound": False,
            "reason": "stages_not_list",
        }

    hits = []

    for index, rec in enumerate(stages):
        if not isinstance(rec, dict):
            continue

        identities = []
        for key in (
            "stage",
            "stage_id",
            "stage_name",
            "id",
            "name",
            "slug",
            "key",
        ):
            value = rec.get(key)
            if isinstance(value, str):
                identities.append((key, value))

        normalized = {v.lower() for _, v in identities}

        if not (normalized & OPPORTUNITY_STAGE_IDS):
            continue

        status_fields = []
        for key in ("status", "stage_status", "overall_status"):
            value = rec.get(key)
            if isinstance(value, str):
                status_fields.append((key, value))

        hits.append({
            "index": index,
            "path": f"stages.{index}",
            "identities": identities,
            "status_fields": status_fields,
            "record": rec,
        })

    if len(hits) != 1:
        return {
            "is_bound": False,
            "reason": f"opportunity_stage_record_count_{len(hits)}",
            "hits": hits,
        }

    hit = hits[0]

    if len(hit["status_fields"]) != 1:
        return {
            "is_bound": False,
            "reason":
                f"opportunity_stage_status_field_count_{len(hit['status_fields'])}",
            "hits": hits,
        }

    status_key, status = hit["status_fields"][0]

    return {
        "is_bound": True,
        "record_path": hit["path"],
        "status_path": f"{hit['path']}.{status_key}",
        "status": status,
        "record": hit["record"],
    }


def workflow_references(
    workflow_dir: Path,
    needle: str,
) -> list[dict[str, Any]]:
    hits = []

    for path in sorted(workflow_dir.rglob("*")):
        if not path.is_file():
            continue

        if path.suffix.lower() not in (
            ".md",
            ".json",
            ".txt",
            ".yaml",
            ".yml",
        ):
            continue

        try:
            text = path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )
        except Exception:
            continue

        if needle not in text:
            continue

        for line_number, line in enumerate(text.splitlines(), 1):
            if needle in line:
                hits.append({
                    "path": str(path.resolve()),
                    "line": line_number,
                    "text": line.strip()[:1000],
                    "sha256": sha256_file(path),
                })

    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    args = ap.parse_args()

    repo = Path(args.repo).resolve()

    v1403_path = repo / V1403_REL
    v1398_path = repo / V1398_REL
    opportunity_path = repo / OPPORTUNITY_REL
    stage_status_path = repo / STAGE_STATUS_REL
    workflow_dir = repo / WORKFLOW_DIR_REL

    for label, path in (
        ("v1403 Forecast closure", v1403_path),
        ("v1398 physical sidecar validation", v1398_path),
        ("existing Opportunity artifact", opportunity_path),
        ("stage-status authority", stage_status_path),
        ("workflow/current", workflow_dir),
    ):
        if not path.exists():
            raise RuntimeError(f"{label} missing: {path}")

    v1403 = read_json(v1403_path)
    v1398 = read_json(v1398_path)
    stage_status = read_json(stage_status_path)

    blockers = []

    if v1403.get("is_ready") is not True:
        blockers.append("v1403_forecast_closure_not_ready")
    if v1403.get("decision") != (
        "FORECAST_LAYER_DOCUMENTED_COMPLETE_ACCEPTED"
    ):
        blockers.append("v1403_forecast_closure_decision_mismatch")
    if v1403.get("forecast_overall_status") != "COMPLETE_ACCEPTED":
        blockers.append("v1403_forecast_not_complete_accepted")
    if v1403.get("downstream_advance_authorized") is not True:
        blockers.append("v1403_downstream_advance_not_authorized")
    if v1403.get("blocker_count") != 0:
        blockers.append("v1403_has_blockers")

    if v1398.get("is_ready") is not True:
        blockers.append("v1398_sidecar_validation_not_ready")
    if v1398.get("matched_join_keys") != EXPECTED_ROWS:
        blockers.append("v1398_sidecar_join_coverage_not_965")
    if v1398.get("missing_join_keys") != 0:
        blockers.append("v1398_missing_join_keys_nonzero")
    if v1398.get("extra_join_keys") != 0:
        blockers.append("v1398_extra_join_keys_nonzero")

    forecast_path = Path(
        v1398["source_forecast"]
    ).resolve()
    sidecar_path = Path(
        v1398["physical_sidecar"]
    ).resolve()

    for label, path in (
        ("closed Forecast authority", forecast_path),
        ("closed Forecast physical sidecar", sidecar_path),
    ):
        if not path.is_file():
            blockers.append(f"{label}_missing:{path}")

    if blockers:
        raise RuntimeError(
            "v1404 preflight blocked: " + "; ".join(blockers)
        )

    opportunity_before = snapshot(opportunity_path)
    forecast_before = snapshot(forecast_path)
    sidecar_before = snapshot(sidecar_path)
    stage_status_before = snapshot(stage_status_path)

    opportunity = parse_jsonl_keys(
        opportunity_path,
        expected_date=DECISION_DATE,
    )
    forecast = parse_jsonl_keys(
        forecast_path,
        expected_date=DECISION_DATE,
    )
    sidecar = parse_jsonl_keys(
        sidecar_path,
        expected_date=DECISION_DATE,
    )

    blockers = []

    for label, rec in (
        ("opportunity", opportunity),
        ("forecast", forecast),
        ("physical_sidecar", sidecar),
    ):
        if rec["binding"] is None:
            blockers.append(f"{label}_join_key_binding_failed")
        if rec["malformed_row_count"] != 0:
            blockers.append(
                f"{label}_malformed_rows:{rec['malformed_row_count']}"
            )
        if rec["matching_rows"] != EXPECTED_ROWS:
            blockers.append(
                f"{label}_row_count_mismatch:{rec['matching_rows']}"
            )
        if rec["symbol_count"] != EXPECTED_SYMBOLS:
            blockers.append(
                f"{label}_symbol_count_mismatch:{rec['symbol_count']}"
            )
        if rec["horizons"] != EXPECTED_HORIZONS:
            blockers.append(
                f"{label}_horizon_mismatch:{rec['horizons']}"
            )
        if rec["unique_key_count"] != EXPECTED_ROWS:
            blockers.append(
                f"{label}_unique_key_count_mismatch:{rec['unique_key_count']}"
            )
        if rec["duplicate_key_count"] != 0:
            blockers.append(
                f"{label}_duplicate_keys:{rec['duplicate_key_count']}"
            )

    opp_keys = set(opportunity["keys"])
    forecast_keys = set(forecast["keys"])
    sidecar_keys = set(sidecar["keys"])

    opp_missing_vs_forecast = sorted(forecast_keys - opp_keys)
    opp_extra_vs_forecast = sorted(opp_keys - forecast_keys)
    opp_missing_vs_sidecar = sorted(sidecar_keys - opp_keys)
    opp_extra_vs_sidecar = sorted(opp_keys - sidecar_keys)

    if opp_missing_vs_forecast:
        blockers.append(
            f"opportunity_missing_forecast_keys:{len(opp_missing_vs_forecast)}"
        )
    if opp_extra_vs_forecast:
        blockers.append(
            f"opportunity_extra_vs_forecast_keys:{len(opp_extra_vs_forecast)}"
        )
    if opp_missing_vs_sidecar:
        blockers.append(
            f"opportunity_missing_physical_sidecar_keys:{len(opp_missing_vs_sidecar)}"
        )
    if opp_extra_vs_sidecar:
        blockers.append(
            f"opportunity_extra_vs_physical_sidecar_keys:{len(opp_extra_vs_sidecar)}"
        )

    if opportunity["forbidden_key_paths"]:
        blockers.append(
            "opportunity_contains_strategy_or_construction_authority_keys:"
            + ",".join(opportunity["forbidden_key_paths"][:30])
        )

    # The accepted architecture keeps physical Forecast outputs separate from
    # Opportunity. Existing Opportunity is compatible when it does NOT embed
    # the new physical fields and its keyset aligns exactly with both Forecast
    # surfaces.
    opportunity_embeds_physical = bool(
        opportunity["physical_key_paths"]
    )

    if opportunity_embeds_physical:
        blockers.append(
            "opportunity_embeds_physical_forecast_fields:"
            + ",".join(opportunity["physical_key_paths"][:30])
        )

    opportunity_stage = bind_opportunity_stage(stage_status)

    if not opportunity_stage.get("is_bound"):
        blockers.append(
            "opportunity_stage_binding_failed:"
            + str(opportunity_stage.get("reason"))
        )
    else:
        if opportunity_stage.get("status") != "COMPLETE_ACCEPTED":
            blockers.append(
                "opportunity_stage_not_complete_accepted:"
                + str(opportunity_stage.get("status"))
            )

    artifact_refs = workflow_references(
        workflow_dir,
        opportunity_path.name,
    )

    if not artifact_refs:
        blockers.append(
            "existing_opportunity_artifact_not_referenced_in_workflow_current"
        )

    # Look for evidence that the workflow calls this Forecast-native /
    # characterization/context rather than strategy-selection authority.
    workflow_text = "\n".join(
        path.read_text(
            encoding="utf-8-sig",
            errors="ignore",
        )
        for path in workflow_dir.rglob("*")
        if path.is_file()
        and path.suffix.lower() in (
            ".md",
            ".json",
            ".txt",
            ".yaml",
            ".yml",
        )
    ).lower()

    forecast_native_documented = (
        "forecast_native" in workflow_text
        or "forecast-native" in workflow_text
        or "forecast native" in workflow_text
    )

    strategy_family_terms_in_row_strings = []
    for rec in opportunity["string_samples"]:
        low = rec["value"].lower()
        if (
            "strategy family eligibility" in low
            or "strategy_family_eligibility" in low
        ):
            strategy_family_terms_in_row_strings.append(rec)

    if strategy_family_terms_in_row_strings:
        blockers.append(
            "opportunity_row_values_reference_strategy_family_eligibility:"
            + str(len(strategy_family_terms_in_row_strings))
        )

    opportunity_after = snapshot(opportunity_path)
    forecast_after = snapshot(forecast_path)
    sidecar_after = snapshot(sidecar_path)
    stage_status_after = snapshot(stage_status_path)

    if opportunity_before != opportunity_after:
        blockers.append("opportunity_artifact_changed_during_validation")
    if forecast_before != forecast_after:
        blockers.append("forecast_artifact_changed_during_validation")
    if sidecar_before != sidecar_after:
        blockers.append("physical_sidecar_changed_during_validation")
    if stage_status_before != stage_status_after:
        blockers.append("stage_status_changed_during_validation")

    ready = not blockers

    compatibility = {
        "artifact_type":
            "signalforge_closed_forecast_existing_opportunity_handoff_compatibility",
        "runtime_version":
            VERSION,
        "status":
            "COMPATIBLE_REUSE_EXISTING" if ready else "BLOCKED",
        "closed_forecast": {
            "decision_date": DECISION_DATE,
            "rows": EXPECTED_ROWS,
            "symbols": EXPECTED_SYMBOLS,
            "horizons": EXPECTED_HORIZONS,
            "authority": forecast_before,
            "physical_sidecar": sidecar_before,
        },
        "existing_opportunity": {
            "authority": opportunity_before,
            "stage_binding": opportunity_stage,
            "workflow_reference_count": len(artifact_refs),
            "workflow_references": artifact_refs,
            "forecast_native_documented_somewhere_in_workflow":
                forecast_native_documented,
            "rows": opportunity["matching_rows"],
            "symbols": opportunity["symbol_count"],
            "horizons": opportunity["horizons"],
            "unique_join_keys": opportunity["unique_key_count"],
            "duplicate_join_keys": opportunity["duplicate_key_count"],
            "forbidden_strategy_or_construction_key_paths":
                opportunity["forbidden_key_paths"],
            "physical_forecast_field_paths":
                opportunity["physical_key_paths"],
            "descriptor_field_paths":
                opportunity["descriptor_key_paths"],
        },
        "join_compatibility": {
            "opportunity_vs_forecast": {
                "matched": len(opp_keys & forecast_keys),
                "missing": len(opp_missing_vs_forecast),
                "extra": len(opp_extra_vs_forecast),
            },
            "opportunity_vs_physical_sidecar": {
                "matched": len(opp_keys & sidecar_keys),
                "missing": len(opp_missing_vs_sidecar),
                "extra": len(opp_extra_vs_sidecar),
            },
        },
        "architecture_interpretation": {
            "forecast_remains_quantitative_authority":
                True,
            "opportunity_role":
                "CHARACTERIZATION_CONTEXT",
            "physical_forecast_remains_separate_from_opportunity":
                not opportunity_embeds_physical,
            "strategy_family_eligibility_in_opportunity":
                False if not opportunity["forbidden_key_paths"] else None,
            "opportunity_rebuild_required":
                False if ready else None,
        },
    }

    out_dir = repo / OUT_REL
    out_dir.mkdir(parents=True, exist_ok=True)

    compatibility_path = (
        out_dir
        / "closed_forecast_existing_opportunity_handoff_compatibility_v1404.json"
    )
    write_json(compatibility_path, compatibility)

    result = {
        "artifact_type":
            "signalforge_closed_forecast_existing_opportunity_handoff_validation",
        "runtime_version":
            VERSION,
        "is_ready":
            ready,
        "decision": (
            "CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_COMPATIBLE_REUSE"
            if ready
            else "CLOSED_FORECAST_EXISTING_OPPORTUNITY_HANDOFF_BLOCKED"
        ),
        "forecast_closed":
            True,
        "opportunity_stage":
            opportunity_stage,
        "opportunity_rows":
            opportunity["matching_rows"],
        "opportunity_symbols":
            opportunity["symbol_count"],
        "opportunity_horizons":
            opportunity["horizons"],
        "opportunity_unique_join_keys":
            opportunity["unique_key_count"],
        "opportunity_duplicate_join_keys":
            opportunity["duplicate_key_count"],
        "forecast_join_matched":
            len(opp_keys & forecast_keys),
        "forecast_join_missing":
            len(opp_missing_vs_forecast),
        "forecast_join_extra":
            len(opp_extra_vs_forecast),
        "physical_sidecar_join_matched":
            len(opp_keys & sidecar_keys),
        "physical_sidecar_join_missing":
            len(opp_missing_vs_sidecar),
        "physical_sidecar_join_extra":
            len(opp_extra_vs_sidecar),
        "strategy_or_construction_authority_key_count":
            len(opportunity["forbidden_key_paths"]),
        "physical_forecast_embedded_in_opportunity":
            opportunity_embeds_physical,
        "opportunity_rebuild_required":
            False if ready else None,
        "forecast_mutation":
            False,
        "opportunity_mutation":
            False,
        "workflow_mutation":
            False,
        "compatibility_manifest":
            str(compatibility_path),
        "compatibility_manifest_sha256":
            sha256_file(compatibility_path),
        "blocker_count":
            len(blockers),
        "blockers":
            blockers,
        "diagnostic_samples": {
            "opportunity_missing_vs_forecast":
                opp_missing_vs_forecast[:20],
            "opportunity_extra_vs_forecast":
                opp_extra_vs_forecast[:20],
            "opportunity_missing_vs_physical_sidecar":
                opp_missing_vs_sidecar[:20],
            "opportunity_extra_vs_physical_sidecar":
                opp_extra_vs_sidecar[:20],
            "forbidden_key_paths":
                opportunity["forbidden_key_paths"][:50],
            "physical_key_paths":
                opportunity["physical_key_paths"][:50],
        },
        "next_gate": (
            "DOCUMENT_CLOSED_FORECAST_TO_EXISTING_OPPORTUNITY_HANDOFF_COMPATIBILITY"
            if ready
            else "RECONCILE_ONLY_REPORTED_V1404_HANDOFF_BLOCKERS"
        ),
    }

    result_path = (
        out_dir
        / "closed_forecast_existing_opportunity_handoff_validation_v1404.json"
    )
    write_json(result_path, result)

    print(
        "--- Closed Forecast -> existing Opportunity handoff validation "
        "v1.0.404 ---"
    )
    print(f"is_ready:                         {ready}")
    print(f"decision:                         {result['decision']}")
    print("forecast_closed:                  True")
    print(f"opportunity_stage_bound:          {opportunity_stage.get('is_bound')}")
    print(f"opportunity_stage_status_path:    {opportunity_stage.get('status_path')}")
    print(f"opportunity_stage_status:         {opportunity_stage.get('status')}")
    print(f"opportunity_rows:                 {opportunity['matching_rows']}")
    print(f"opportunity_symbols:              {opportunity['symbol_count']}")
    print(f"opportunity_horizons:             {opportunity['horizons']}")
    print(f"opportunity_unique_join_keys:     {opportunity['unique_key_count']}")
    print(f"opportunity_duplicate_join_keys:  {opportunity['duplicate_key_count']}")
    print(f"forecast_join_matched:            {len(opp_keys & forecast_keys)}")
    print(f"forecast_join_missing:            {len(opp_missing_vs_forecast)}")
    print(f"forecast_join_extra:              {len(opp_extra_vs_forecast)}")
    print(f"physical_sidecar_join_matched:    {len(opp_keys & sidecar_keys)}")
    print(f"physical_sidecar_join_missing:    {len(opp_missing_vs_sidecar)}")
    print(f"physical_sidecar_join_extra:      {len(opp_extra_vs_sidecar)}")
    print(
        f"strategy_or_construction_authority_key_count:"
        f"{len(opportunity['forbidden_key_paths'])}"
    )
    print(
        f"physical_forecast_embedded_in_opportunity:"
        f"{opportunity_embeds_physical}"
    )
    print(
        "opportunity_role:                 "
        "CHARACTERIZATION_CONTEXT"
    )
    print(
        f"opportunity_rebuild_required:     "
        f"{False if ready else None}"
    )
    print("forecast_mutation:                False")
    print("opportunity_mutation:             False")
    print("workflow_mutation:                False")
    print(f"blocker_count:                     {len(blockers)}")

    for blocker in blockers:
        print(f"  BLOCKER: {blocker}")

    print(f"compatibility_manifest:            {compatibility_path}")
    print(f"next_gate:                         {result['next_gate']}")
    print(f"evidence:                          {result_path}")

    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
