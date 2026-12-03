"""Isolated successor adapter sharing the accepted certificate completeness filter.

This module is a development candidate only. It does not change the accepted
v108 resolver or grant preflight, lease, permit, or execution authority.
"""
from __future__ import annotations

from datetime import date as _date
from pathlib import Path
import types
from typing import Any

from tools.workflow.historical_replay import (
    sustain103_forecast_binding_qualification_adapter_v100 as certificate_adapter,
)
from tools.workflow.historical_replay import (
    sustain103_successor_runtime_release_resolver_v108 as accepted_v108,
)

SuccessorReleaseBlocked = accepted_v108.SuccessorReleaseBlocked
_CACHE: dict[tuple[str, str], Any] = {}
_AUDIT: list[dict[str, Any]] = []


def clear_audit() -> None:
    _AUDIT.clear()


def audit_snapshot() -> list[dict[str, Any]]:
    return [dict(row) for row in _AUDIT]


def bind_qualification_context(mapping: dict[str, Any], *, registry_root: Path,
                               repo: Path, source_root: Path, batch_id: str,
                               max_dates: int) -> None:
    accepted_v108.bind_qualification_context(
        mapping, registry_root=registry_root, repo=repo, source_root=source_root,
        batch_id=batch_id, max_dates=max_dates,
    )


def _filtered_resolver(mapping: dict[str, Any], repo: Path):
    key = (mapping["effective_map_sha256"], str(repo))
    cached = _CACHE.get(key)
    if cached is not None:
        return cached

    original = accepted_v108.base_resolver.v100_source._adapted_qualification(mapping)
    namespace = dict(original.__globals__)
    original_resolve = namespace["resolve"]

    def resolve_with_complete_certificates(target, selections, checks):
        coarse_fields = (
            "producer_configuration_group", "stage06_source_sha256",
            "stage13_source_sha256", "stage06_chain_storage_mode",
        )
        coarse = [candidate for candidate in selections if all(
            candidate.get("binding", {}).get(name) == target.get("binding", {}).get(name)
            for name in coarse_fields
        )]
        retained, omitted = certificate_adapter.filter_noncertifying_candidates(
            target, selections
        )
        target_identity = certificate_adapter.qualification.certificate_identity(target)
        full_matches = []
        identity_rejections = []
        for candidate in retained:
            binding = candidate.get("binding", {})
            if not all(binding.get(name) == target.get("binding", {}).get(name)
                       for name in coarse_fields):
                continue
            try:
                candidate_identity = certificate_adapter.qualification.certificate_identity(candidate)
            except (KeyError, TypeError):
                # The shared filter should have removed incomplete coarse matches.
                raise
            if candidate_identity == target_identity:
                full_matches.append(candidate.get("decision_date"))
            else:
                identity_rejections.append(candidate.get("decision_date"))

        result = original_resolve(target, retained, checks)
        proof_dates = []
        for candidate_date in full_matches:
            proof = next((row for row in checks if row.get("decision_date") == candidate_date), None)
            if (proof and proof.get("deterministic") is True and
                    proof.get("payload_file_sha256_replay1") == proof.get("payload_file_sha256_replay2")):
                proof_dates.append(candidate_date)
        _AUDIT.append({
            "target_date": target.get("decision_date"),
            "coarse_candidates_examined": len(coarse),
            "incomplete_candidates_excluded": omitted,
            "full_identity_match_dates": sorted(full_matches),
            "deterministic_match_dates": sorted(proof_dates),
            "complete_identity_nonmatches": sorted(identity_rejections),
            "result_payload_count": len(result) if isinstance(result, dict) else None,
        })
        return result

    namespace["resolve"] = resolve_with_complete_certificates
    wrapped = types.FunctionType(
        original.__code__, namespace, original.__name__, original.__defaults__, original.__closure__
    )
    _CACHE[key] = wrapped
    return wrapped


def qualification(date: str) -> dict[str, str]:
    """Use one completeness filter for inherited and June 27 qualifications.

    June 27 delegates to the accepted v108 route, which uses the same
    ``filter_noncertifying_candidates`` helper and retains its forecast evidence
    checks. Other dates use the same helper before the unchanged resolver.
    """
    bound = accepted_v108._QUALIFICATION_CONTEXT.get()
    if bound is None:
        raise SuccessorReleaseBlocked("RELEASE_QUALIFICATION_CONTEXT_REQUIRED")
    mapping, repo, _source_root = bound
    try:
        _date.fromisoformat(date)
    except (TypeError, ValueError) as exc:
        raise SuccessorReleaseBlocked("QUALIFICATION_DATE_INVALID") from exc
    if date == accepted_v108.registry_v104.DATE:
        return accepted_v108.qualification(date)
    try:
        return _filtered_resolver(mapping, repo)(date)
    except Exception as exc:
        if isinstance(exc, SuccessorReleaseBlocked):
            raise
        raise SuccessorReleaseBlocked(
            "PRODUCTION_DATE_QUALIFICATION_BLOCKED:" + str(exc)
        ) from exc
