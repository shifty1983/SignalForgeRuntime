"""Opportunity characterization context for bounded Construction scheduling.

Opportunity is non-authoritative here:
- it cannot add/remove topology operators;
- it cannot change hard search caps;
- it cannot supply historical expectancy;
- it cannot perform final economic ranking.

The accepted Opportunity bundle is canonicalized into an opaque characterization
fingerprint. That fingerprint is used only as a deterministic tie-break over
the complete already-accepted operator set.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Mapping, Sequence

CONTEXT_VERSION = "1.0.443"
EXPECTED_HORIZONS = (5, 10, 20, 40, 60)

BANNED_KEY_FRAGMENTS = (
    "strategy_family",
    "eligib",
    "expectancy",
    "historical_rank",
    "historical_score",
    "live_rank",
)

JOIN_OR_PROVENANCE_KEYS = {
    "symbol",
    "underlying_symbol",
    "decision_date",
    "observation_date",
    "quote_date",
    "as_of",
    "horizon",
    "horizon_days",
    "source",
    "source_path",
    "source_file",
    "source_sha256",
    "row_number",
    "line_number",
    "artifact",
    "artifact_path",
    "artifact_sha256",
}


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value

    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)

    if isinstance(value, Mapping):
        return {
            str(key): _jsonable(child)
            for key, child in sorted(
                value.items(),
                key=lambda item: str(item[0]).lower(),
            )
        }

    if isinstance(value, (list, tuple)):
        return [_jsonable(child) for child in value]

    return str(value)


def _is_excluded_key(key: str) -> bool:
    low = str(key).lower()

    if low in JOIN_OR_PROVENANCE_KEYS:
        return True

    return any(
        fragment in low
        for fragment in BANNED_KEY_FRAGMENTS
    )


def _sanitize_mapping(
    obj: Mapping[str, Any],
    *,
    included_paths: list[str],
    excluded_paths: list[str],
    prefix: str = "",
) -> dict[str, Any]:
    out = {}

    for key, value in sorted(
        obj.items(),
        key=lambda item: str(item[0]).lower(),
    ):
        key_text = str(key)
        path = f"{prefix}.{key_text}" if prefix else key_text

        if _is_excluded_key(key_text):
            excluded_paths.append(path)
            continue

        if isinstance(value, Mapping):
            child = _sanitize_mapping(
                value,
                included_paths=included_paths,
                excluded_paths=excluded_paths,
                prefix=path,
            )
            if child:
                out[key_text] = child
            continue

        included_paths.append(path)
        out[key_text] = _jsonable(value)

    return out


def _scalar(
    row: Mapping[str, Any],
    names: Sequence[str],
) -> Any:
    lowered = {str(name).lower() for name in names}

    for key, value in row.items():
        if str(key).lower() in lowered:
            if value is not None and not isinstance(
                value,
                (dict, list, tuple),
            ):
                return value

    return None


def build_opportunity_context(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    if len(rows) != 5:
        raise ValueError(
            f"Opportunity bundle row count {len(rows)} != 5"
        )

    normalized = []
    symbols = set()
    decision_dates = set()
    horizons = set()
    included_paths: list[str] = []
    excluded_paths: list[str] = []

    for raw in rows:
        row = dict(raw)

        symbol = str(
            _scalar(
                row,
                ("symbol", "underlying_symbol"),
            )
            or ""
        ).strip().upper()

        decision_date = str(
            _scalar(
                row,
                (
                    "decision_date",
                    "observation_date",
                    "quote_date",
                    "as_of",
                ),
            )
            or ""
        )[:10]

        horizon_raw = _scalar(
            row,
            ("horizon_days", "horizon"),
        )

        try:
            horizon = int(horizon_raw)
        except Exception as exc:
            raise ValueError(
                f"invalid Opportunity horizon: {horizon_raw}"
            ) from exc

        symbols.add(symbol)
        decision_dates.add(decision_date)
        horizons.add(horizon)

        characterization = _sanitize_mapping(
            row,
            included_paths=included_paths,
            excluded_paths=excluded_paths,
        )

        normalized.append({
            "horizon_days": horizon,
            "characterization": characterization,
        })

    if "" in symbols or len(symbols) != 1:
        raise ValueError(
            f"Opportunity symbol binding invalid: {sorted(symbols)}"
        )

    if "" in decision_dates or len(decision_dates) != 1:
        raise ValueError(
            f"Opportunity date binding invalid: {sorted(decision_dates)}"
        )

    if tuple(sorted(horizons)) != EXPECTED_HORIZONS:
        raise ValueError(
            f"Opportunity horizons mismatch: {sorted(horizons)}"
        )

    if not included_paths:
        raise ValueError(
            "Opportunity bundle has no characterization fields "
            "after authority/provenance exclusions"
        )

    normalized.sort(
        key=lambda row: row["horizon_days"]
    )

    payload = {
        "symbol": next(iter(symbols)),
        "decision_date": next(iter(decision_dates)),
        "horizons": list(EXPECTED_HORIZONS),
        "characterization_by_horizon": normalized,
    }

    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )

    fingerprint = hashlib.sha256(
        canonical.encode("utf-8")
    ).hexdigest()

    return {
        "context_version": CONTEXT_VERSION,
        "symbol": payload["symbol"],
        "decision_date": payload["decision_date"],
        "horizons": payload["horizons"],
        "characterization_by_horizon":
            payload["characterization_by_horizon"],
        "included_field_paths":
            sorted(set(included_paths)),
        "excluded_field_paths":
            sorted(set(excluded_paths)),
        "included_field_path_count":
            len(set(included_paths)),
        "excluded_field_path_count":
            len(set(excluded_paths)),
        "context_fingerprint":
            fingerprint,
        "authority":
            "CHARACTERIZATION_CONTEXT_TIEBREAK_ONLY",
    }


def operator_schedule_order(
    accepted_operator_ids: Sequence[str],
    opportunity_context: Mapping[str, Any] | None,
) -> tuple[str, ...]:
    operator_ids = tuple(str(x) for x in accepted_operator_ids)

    if len(operator_ids) != len(set(operator_ids)):
        raise ValueError("accepted operator IDs contain duplicates")

    if opportunity_context is None:
        return operator_ids

    fingerprint = str(
        opportunity_context.get("context_fingerprint")
        or ""
    ).strip()

    if not fingerprint:
        raise ValueError(
            "Opportunity context fingerprint missing"
        )

    return tuple(
        sorted(
            operator_ids,
            key=lambda operator_id: (
                hashlib.sha256(
                    (
                        fingerprint
                        + "|"
                        + operator_id
                    ).encode("utf-8")
                ).hexdigest(),
                operator_id,
            ),
        )
    )


def validate_context_contract() -> tuple[str, ...]:
    blockers = []

    if EXPECTED_HORIZONS != (5, 10, 20, 40, 60):
        blockers.append("opportunity_horizon_contract_changed")

    if not BANNED_KEY_FRAGMENTS:
        blockers.append("banned_authority_key_contract_empty")

    return tuple(blockers)
