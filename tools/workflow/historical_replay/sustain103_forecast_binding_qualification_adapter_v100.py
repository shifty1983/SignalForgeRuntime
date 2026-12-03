"""Isolated, evidence-bound adapter for June 27 qualification certificates.

The June 27 forecast binding is present in the frozen call input and manifest.
One legacy selection row has only the four coarse group fields and cannot be
used as a full configuration certificate. This adapter omits only such
non-certifying rows from the candidate set; the unchanged production resolver
still requires exact full identity and deterministic replay certificates.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import types

from signalforge.runtime.storage_governance_v100 import require, sha
from tools.workflow.historical_replay import production_configuration_qualification_v100 as qualification
from tools.workflow.historical_replay import storage_governed_recovery_lifecycle_v100 as storage
from tools.workflow.historical_replay import sustain103_qualified_source_transition_resolver_v100 as transitions

ROOT = Path(__file__).resolve().parents[3]
DATE = "2023-06-27"
CALLS_PATH = storage.DESIGN / "frozen_reconstruction_call_inputs_v100.jsonl"
MANIFEST_PATH = storage.DESIGN / "bulk_recovery_manifest_v100.jsonl"
CALLS_SHA256 = storage.CALLS_SHA
MANIFEST_SHA256 = storage.MANIFEST_SHA
FORECAST_RELATIVE_PATH = Path(
    "artifacts/current_run/04_v148_native_horizon_ramp_full_materialization_v1268/"
    "decision_date=2023-06-27/signalforge_calibrated_forecast_replay_v148.jsonl"
)
FORECAST_SHA256 = "c486174f0f5a71ec2195a9744d3646dcc343ecbc02491c3afee0e984da9ac0dd"
PARTITION_ACCEPTANCE_SHA256 = "13171fbf29a4fef7b2270a67a8ffe2bcc2f21caf7e94ff01d59259b9e4c651ee"
FORECAST_SUMMARY_SHA256 = "4e437804344ca55e08b903a89422f22d953e98352ec7b7ef804abc6a1f0579cd"
MATERIALIZATION_EVIDENCE_SHA256 = "c4cbd5908124010688fb5764622ebc472e7dbb4c3f670c5f6e79a3d2ef8f4776"
MODEL_MAP_PATH = Path(
    "artifacts/target_specific_forecast_refinement_v147_20260822T104703Z/"
    "target_specific_forecast_model_map_v147.json"
)
MODEL_MAP_SHA256 = "af8c284c14d6064c39a7300aadc95c471f1e42052f8de466f5b311a7c94d6706"
ORIGINAL_FAILED_LEASE = transitions.ORIGINAL_FAILED_LEASE
SUCCESSOR_LINEAGE = transitions.SUCCESSOR_LINEAGE
IDENTITY_FIELDS = frozenset({
    "producer_configuration_group", "stage06_source_sha256", "stage13_source_sha256",
    "stage06_chain_storage_mode", "forecast_binding", "forecast_explicit_reuse_marker",
    "multiplier_registry_binding",
})
COARSE_FIELDS = (
    "producer_configuration_group", "stage06_source_sha256", "stage13_source_sha256",
    "stage06_chain_storage_mode",
)


class ForecastBindingBlocked(RuntimeError):
    pass


def _canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def _rows_for_date(path: Path, date: str) -> list[dict]:
    return [row for row in _read_jsonl(path) if row.get("decision_date") == date]


def _coarse_match(candidate: dict, target: dict) -> bool:
    binding = candidate.get("binding")
    target_binding = target.get("binding")
    return isinstance(binding, dict) and isinstance(target_binding, dict) and all(
        key in binding and key in target_binding and binding[key] == target_binding[key]
        for key in COARSE_FIELDS
    )


def filter_noncertifying_candidates(row: dict, selections: list[dict]) -> tuple[list[dict], list[dict]]:
    """Drop only coarse-matching records that cannot form full identities.

    Incomplete rows are not promoted or filled from the target row. If complete
    matching evidence is insufficient, the original resolver remains the
    authority and rejects the date.
    """
    retained, omitted = [], []
    for candidate in selections:
        if _coarse_match(candidate, row):
            binding = candidate.get("binding")
            missing = sorted(IDENTITY_FIELDS - set(binding))
            if not missing:
                try:
                    qualification.certificate_identity(candidate)
                except KeyError as exc:
                    missing = [str(exc.args[0]) if exc.args else "certificate_identity"]
                except TypeError:
                    missing = ["malformed_certificate_identity"]
            if missing:
                omitted.append({"decision_date": candidate.get("decision_date"), "missing_identity_fields": missing})
                continue
        retained.append(candidate)
    return retained, omitted


def _verify_forecast_contract(row: dict, manifest: dict) -> dict:
    """Verify the exact frozen June 27 binding against its producer evidence."""
    require(row.get("decision_date") == manifest.get("decision_date") == DATE,
            "FORECAST_BINDING_DATE_MISMATCH")
    binding = row.get("binding")
    record = row.get("historical_manifest_record")
    authorities = manifest.get("input_authorities", {}).get("accepted_forecast_path")
    require(isinstance(binding, dict) and isinstance(record, dict) and isinstance(authorities, dict),
            "FORECAST_BINDING_EVIDENCE_SCHEMA_INVALID")
    require(binding.get("forecast_binding") == "EXACT_ACCEPTED_ARTIFACT_CONSUMPTION_ORACLE" and
            binding.get("forecast_explicit_reuse_marker") is True,
            "FORECAST_BINDING_CONTRACT_INVALID")

    relative = Path(record.get("accepted_forecast_path", ""))
    require(relative.as_posix() == FORECAST_RELATIVE_PATH.as_posix(), "FORECAST_BINDING_PATH_MISMATCH")
    forecast_path = (ROOT / relative).resolve()
    require(forecast_path.is_relative_to(ROOT / "artifacts/current_run"), "FORECAST_BINDING_OUTSIDE_AUTHORITY_ROOT")
    expected_hash = binding.get("forecast_source_sha256")
    require(expected_hash == record.get("accepted_forecast_sha256") == authorities.get("sha256") == FORECAST_SHA256,
            "FORECAST_BINDING_HASH_DISAGREEMENT")
    require(record.get("accepted_forecast_physically_present") is True and
            authorities.get("path", "").replace("\\", "/") == relative.as_posix() and
            authorities.get("bulk_preflight_full_sha_required") is True,
            "FORECAST_BINDING_AUTHORITY_RECORD_INVALID")
    require(forecast_path.is_file() and forecast_path.stat().st_size == authorities.get("bytes") and
            sha(forecast_path) == expected_hash, "ACCEPTED_FORECAST_ARTIFACT_CHANGED")

    metadata = row.get("metadata", {}).get("04_FORECAST.COMPLETE.json", {})
    require(metadata.get("status") == "COMPLETE" and metadata.get("reused") is True and
            metadata.get("source_sha256") == expected_hash and
            metadata.get("source", "").replace("\\", "/") == relative.as_posix(),
            "FORECAST_CHECKPOINT_BINDING_MISMATCH")
    require(manifest.get("producer_configuration_binding") == binding,
            "FORECAST_BINDING_FROZEN_MANIFEST_DISAGREEMENT")

    date_dir = forecast_path.parent
    acceptance_path = date_dir / "partition_acceptance_v1268.json"
    summary_path = date_dir / "calibrated_multi_target_forecast_replay_summary.json"
    evidence_path = date_dir.parent / "full_materialization_evidence_v1268.json"
    for path, digest in ((acceptance_path, PARTITION_ACCEPTANCE_SHA256),
                         (summary_path, FORECAST_SUMMARY_SHA256),
                         (evidence_path, MATERIALIZATION_EVIDENCE_SHA256),
                         (ROOT / MODEL_MAP_PATH, MODEL_MAP_SHA256)):
        require(path.is_file() and sha(path) == digest, "FORECAST_PRODUCER_EVIDENCE_CHANGED:" + path.name)
    acceptance, summary, materialization = map(_read_json, (acceptance_path, summary_path, evidence_path))
    require(acceptance.get("artifact_type") == "signalforge_v148_native_horizon_ramp_partition_acceptance" and
            acceptance.get("classification") == "FORECAST_AVAILABLE" and
            acceptance.get("decision_date") == DATE and acceptance.get("forecast_sha256") == expected_hash and
            acceptance.get("forecast_size_bytes") == forecast_path.stat().st_size and
            acceptance.get("row_count") == 965 and acceptance.get("symbol_count") == 193 and
            acceptance.get("horizons") == [5, 10, 20, 40, 60] and
            acceptance.get("horizon_row_counts") == {str(h): 193 for h in (5, 10, 20, 40, 60)},
            "FORECAST_PARTITION_ACCEPTANCE_INVALID")
    require(summary.get("decision_date") == DATE and summary.get("version") == "1.4.8" and
            summary.get("forecast_count") == 965 and summary.get("symbol_count") == 193 and
            summary.get("horizon_count") == 5 and summary.get("chronology_failure_count") == 0 and
            summary.get("is_ready") is True and summary.get("strategy_selection_used") is False,
            "FORECAST_PRODUCER_SUMMARY_INVALID")
    require(materialization.get("runtime_version") == "1.0.269" and
            Path(materialization.get("model_map", "")).resolve() == (ROOT / MODEL_MAP_PATH).resolve() and
            materialization.get("frozen_forecast_source_modified_on_disk") is False,
            "FORECAST_MATERIALIZATION_PROVENANCE_INVALID")

    forecasts = _read_jsonl(forecast_path)
    keys = [(item.get("symbol"), item.get("horizon_days")) for item in forecasts]
    require(len(forecasts) == 965 and len(set(keys)) == 965 and
            {item.get("decision_date") for item in forecasts} == {DATE} and
            {item.get("horizon_days") for item in forecasts} == {5, 10, 20, 40, 60} and
            {item.get("provenance", {}).get("engine_version") for item in forecasts} == {"1.4.8"} and
            {item.get("provenance", {}).get("chronology_rule") for item in forecasts} ==
            {"target_end_strictly_before_decision_as_of"}, "FORECAST_ARTIFACT_GRAIN_OR_PROVENANCE_INVALID")
    return {
        "date": DATE,
        "binding": binding["forecast_binding"],
        "explicit_reuse": binding["forecast_explicit_reuse_marker"],
        "forecast_path": relative.as_posix(),
        "forecast_sha256": expected_hash,
        "forecast_bytes": forecast_path.stat().st_size,
        "producer_engine": "CalibratedMultiTargetForecastingEngine",
        "producer_version": "1.4.8",
        "runtime_version": "1.0.269",
        "model_map_sha256": MODEL_MAP_SHA256,
        "chronology_rule": "target_end_strictly_before_decision_as_of",
        "row_count": len(forecasts),
        "symbol_count": len({item["symbol"] for item in forecasts}),
        "horizons": [5, 10, 20, 40, 60],
        "partition_acceptance_sha256": PARTITION_ACCEPTANCE_SHA256,
        "summary_sha256": FORECAST_SUMMARY_SHA256,
        "materialization_evidence_sha256": MATERIALIZATION_EVIDENCE_SHA256,
    }


def verify_authoritative_forecast_binding(date: str = DATE) -> tuple[dict, dict, dict]:
    require(date == DATE, "DATE_OUTSIDE_FORECAST_BINDING_SCOPE")
    require(sha(CALLS_PATH) == CALLS_SHA256 and sha(MANIFEST_PATH) == MANIFEST_SHA256,
            "FROZEN_RECONSTRUCTION_INPUTS_CHANGED")
    call_rows, manifest_rows = _rows_for_date(CALLS_PATH, date), _rows_for_date(MANIFEST_PATH, date)
    require(len(call_rows) == len(manifest_rows) == 1, "FORECAST_BINDING_DATE_RECORD_AMBIGUOUS")
    row, manifest = call_rows[0], manifest_rows[0]
    verified = _verify_forecast_contract(row, manifest)
    return row, manifest, verified


def qualify_successor_date(*, date: str, successor_lineage: str, lease_id: str,
                           permit: dict, isolation_scope: str,
                           source_map: dict | None = None) -> dict:
    """Call the unchanged production qualification body in isolated scope."""
    require(isolation_scope == "ISOLATED_QUALIFICATION_ONLY", "LIVE_SOURCE_AUTHORITY_NOT_GRANTED")
    require(successor_lineage == SUCCESSOR_LINEAGE, "WRONG_SUCCESSOR_LINEAGE")
    require(lease_id and lease_id != ORIGINAL_FAILED_LEASE, "ORIGINAL_FAILED_LEASE_FORBIDDEN")
    mapping = transitions.effective_source_map()
    require(source_map is None or source_map == mapping, "EFFECTIVE_SOURCE_MAP_CHANGED")
    require(permit.get("lineage_kind") == "JUNE27_EXCEPTIONAL_SUCCESSOR" and
            permit.get("exception_attempt_id") == transitions.ORIGINAL_FAILED_ATTEMPT and
            permit.get("source_transition_map_sha256") == mapping["effective_map_sha256"] and
            permit.get("successor_candidate_zip_sha256") == transitions.SUCCESSOR_CANDIDATE_SHA256,
            "SUCCESSOR_PERMIT_SOURCE_MAP_BINDING_REQUIRED")

    row, _, forecast_evidence = verify_authoritative_forecast_binding(date)
    adapted = transitions._adapted_qualification(mapping)
    namespace = dict(adapted.__globals__)
    original_resolve = namespace["resolve"]
    omission_log: list[dict] = []

    def resolve_complete_certificates(target: dict, selections: list[dict], checks: list[dict]):
        filtered, omitted = filter_noncertifying_candidates(target, selections)
        omission_log.extend(omitted)
        return original_resolve(target, filtered, checks)

    namespace["resolve"] = resolve_complete_certificates
    isolated_function = types.FunctionType(adapted.__code__, namespace, adapted.__name__,
                                           adapted.__defaults__, adapted.__closure__)
    expected_payloads = isolated_function(date)
    require(isinstance(expected_payloads, dict) and len(expected_payloads) == 10,
            "PRODUCTION_QUALIFICATION_RESULT_INVALID")
    return {
        "decision": "READ_ONLY_PRODUCTION_QUALIFICATION_PASSED",
        "date": date,
        "lineage": successor_lineage,
        "lease_id": lease_id,
        "forecast_binding_evidence": forecast_evidence,
        "qualification_payload_hashes": expected_payloads,
        "noncertifying_selection_rows_omitted": omission_log,
        "production_authority_granted": False,
        "historical_reconstruction_executed": False,
        "production_state_mutated": False,
    }
