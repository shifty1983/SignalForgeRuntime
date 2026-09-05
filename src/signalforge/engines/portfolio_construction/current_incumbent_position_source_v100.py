from __future__ import annotations

import hashlib
import json
import math
from typing import Any, Mapping, Sequence

MODEL_ID = "signalforge_current_incumbent_position_source_v100"
MODEL_VERSION = "1.0.0"
SNAPSHOT_ARTIFACT_TYPE = "signalforge_current_incumbent_positions_snapshot_v100"

ALLOWED_ENVIRONMENTS = {"PAPER", "SIMULATED"}
ALLOWED_LEG_SIDES = {"LONG", "SHORT"}

REQUIRED_SNAPSHOT_FIELDS = (
    "artifact_type",
    "schema_version",
    "snapshot_id",
    "as_of_timestamp",
    "environment",
    "source_system",
    "positions",
)

REQUIRED_POSITION_FIELDS = (
    "position_id",
    "symbol",
    "structure_quantity",
    "legs",
)

REQUIRED_LEG_FIELDS = (
    "contract_identifier",
    "side",
    "structure_leg_quantity",
)


def _nonempty(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{field}_required")
    return text


def _positive(value: Any, field: str) -> float:
    if value is None or isinstance(value, bool):
        raise ValueError(f"{field}_required")
    try:
        x = float(value)
    except Exception as exc:
        raise ValueError(f"{field}_must_be_positive_finite") from exc
    if not math.isfinite(x) or x <= 0:
        raise ValueError(f"{field}_must_be_positive_finite")
    return x


def validate_snapshot(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    missing = [
        field for field in REQUIRED_SNAPSHOT_FIELDS
        if field not in snapshot
    ]
    if missing:
        raise ValueError(f"snapshot_missing_fields:{missing}")

    if snapshot["artifact_type"] != SNAPSHOT_ARTIFACT_TYPE:
        raise ValueError("snapshot_artifact_type_invalid")

    if str(snapshot["schema_version"]) != MODEL_VERSION:
        raise ValueError("snapshot_schema_version_invalid")

    _nonempty(snapshot["snapshot_id"], "snapshot_id")
    _nonempty(snapshot["as_of_timestamp"], "as_of_timestamp")
    _nonempty(snapshot["source_system"], "source_system")

    environment = str(snapshot["environment"]).strip().upper()
    if environment not in ALLOWED_ENVIRONMENTS:
        raise ValueError(
            "snapshot_environment_must_be_PAPER_or_SIMULATED"
        )

    positions = snapshot["positions"]
    if not isinstance(positions, list):
        raise ValueError("positions_must_be_list")

    position_ids = set()
    contract_occurrences = 0

    normalized_positions = []
    for p_index, position in enumerate(positions):
        if not isinstance(position, Mapping):
            raise ValueError(
                f"position_{p_index}_must_be_object"
            )

        missing_position = [
            field for field in REQUIRED_POSITION_FIELDS
            if field not in position
        ]
        if missing_position:
            raise ValueError(
                f"position_{p_index}_missing_fields:{missing_position}"
            )

        position_id = _nonempty(
            position["position_id"], f"position_{p_index}.position_id"
        )
        if position_id in position_ids:
            raise ValueError(
                f"duplicate_position_id:{position_id}"
            )
        position_ids.add(position_id)

        symbol = _nonempty(
            position["symbol"], f"position_{p_index}.symbol"
        ).upper()
        structure_quantity = _positive(
            position["structure_quantity"],
            f"position_{p_index}.structure_quantity",
        )

        legs = position["legs"]
        if not isinstance(legs, list) or not legs:
            raise ValueError(
                f"position_{p_index}.legs_required"
            )

        normalized_legs = []
        for l_index, leg in enumerate(legs):
            if not isinstance(leg, Mapping):
                raise ValueError(
                    f"position_{p_index}.leg_{l_index}_must_be_object"
                )

            missing_leg = [
                field for field in REQUIRED_LEG_FIELDS
                if field not in leg
            ]
            if missing_leg:
                raise ValueError(
                    f"position_{p_index}.leg_{l_index}_missing_fields:"
                    f"{missing_leg}"
                )

            contract_id = _nonempty(
                leg["contract_identifier"],
                f"position_{p_index}.leg_{l_index}.contract_identifier",
            )
            side = str(leg["side"]).strip().upper()
            if side not in ALLOWED_LEG_SIDES:
                raise ValueError(
                    f"position_{p_index}.leg_{l_index}.side_invalid:{side}"
                )
            leg_ratio = _positive(
                leg["structure_leg_quantity"],
                f"position_{p_index}.leg_{l_index}.structure_leg_quantity",
            )

            normalized_leg = dict(leg)
            normalized_leg["contract_identifier"] = contract_id
            normalized_leg["side"] = side
            normalized_leg["structure_leg_quantity"] = leg_ratio
            normalized_leg["current_contract_quantity"] = (
                structure_quantity * leg_ratio
            )

            # Historical entry basis is allowed for accounting/provenance only.
            # It is not required for forward action utility.
            entry_price = leg.get("average_entry_price")
            if entry_price is not None:
                try:
                    entry_price_value = float(entry_price)
                except Exception as exc:
                    raise ValueError(
                        f"position_{p_index}.leg_{l_index}."
                        "average_entry_price_nonfinite"
                    ) from exc
                if not math.isfinite(entry_price_value):
                    raise ValueError(
                        f"position_{p_index}.leg_{l_index}."
                        "average_entry_price_nonfinite"
                    )
                normalized_leg["average_entry_price"] = entry_price_value

            contract_occurrences += 1
            normalized_legs.append(normalized_leg)

        normalized_position = dict(position)
        normalized_position["position_id"] = position_id
        normalized_position["symbol"] = symbol
        normalized_position["structure_quantity"] = structure_quantity
        normalized_position["legs"] = normalized_legs
        normalized_positions.append(normalized_position)

    normalized = dict(snapshot)
    normalized["environment"] = environment
    normalized["positions"] = normalized_positions
    normalized["position_count"] = len(normalized_positions)
    normalized["leg_count"] = contract_occurrences
    normalized["authoritative_zero_incumbents"] = (
        len(normalized_positions) == 0
    )
    return normalized


def canonical_snapshot_sha256(
    snapshot: Mapping[str, Any]
) -> str:
    normalized = validate_snapshot(snapshot)
    payload = json.dumps(
        normalized,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def build_empty_snapshot(
    *,
    snapshot_id: str,
    as_of_timestamp: str,
    environment: str,
    source_system: str,
) -> dict[str, Any]:
    # This helper only constructs an explicit zero-position snapshot when a
    # caller with source authority invokes it. The workflow never calls it
    # automatically.
    snapshot = {
        "artifact_type": SNAPSHOT_ARTIFACT_TYPE,
        "schema_version": MODEL_VERSION,
        "snapshot_id": snapshot_id,
        "as_of_timestamp": as_of_timestamp,
        "environment": environment,
        "source_system": source_system,
        "positions": [],
    }
    return validate_snapshot(snapshot)
