from __future__ import annotations

import argparse
import hashlib
import json
import re
import textwrap
from pathlib import Path


POLICY_VERSION = "historical_compact_v1"


RETENTION_TEMPLATE = r'''
SIGNALFORGE_RETENTION_POLICY_VERSION = "__POLICY_VERSION__"

SIGNALFORGE_TARGET_DELTAS_BY_SYMBOL = __TARGET_DELTA_MAP__

SIGNALFORGE_GENERAL_LIMIT = 100
SIGNALFORGE_DIRECTIONAL_LIMIT = 100

SIGNALFORGE_MIN_DTE = 7
SIGNALFORGE_MAX_DTE = 90

SIGNALFORGE_MIN_MONEYNESS = 0.80
SIGNALFORGE_MAX_MONEYNESS = 1.20

SIGNALFORGE_MAX_SPREAD_PCT = 0.15
SIGNALFORGE_MIN_OPEN_INTEREST = 100
SIGNALFORGE_MIN_VOLUME = 1


def _sf_number(value):
    if value is None:
        return None

    try:
        number = float(value)
    except Exception:
        return None

    if number != number:
        return None

    return number


def _sf_contract_symbol(row):
    return str(
        row.get("contract_symbol")
        or row.get("option_symbol")
        or ""
    )


def _sf_right(row):
    value = str(
        row.get("right")
        or ""
    ).strip().lower()

    if value in (
        "call",
        "c",
        "optionright.call",
        "0",
    ):
        return "call"

    if value in (
        "put",
        "p",
        "optionright.put",
        "1",
    ):
        return "put"

    return value


def _sf_spread_pct(row):
    bid = _sf_number(
        row.get("bid")
    )

    ask = _sf_number(
        row.get("ask")
    )

    if (
        bid is None
        or ask is None
        or bid < 0
        or ask <= 0
        or ask < bid
    ):
        return None

    mid = (
        bid + ask
    ) / 2.0

    if mid <= 0:
        return None

    return (
        ask - bid
    ) / mid


def _sf_liquidity_score(row):
    open_interest = (
        _sf_number(
            row.get("open_interest")
        )
        or 0.0
    )

    volume = (
        _sf_number(
            row.get("volume")
        )
        or 0.0
    )

    return (
        min(
            open_interest / 1000.0,
            2.0,
        )
        + min(
            volume / 100.0,
            2.0,
        )
    )


def _sf_direction_matches(
    row,
    target_delta,
):
    delta = _sf_number(
        row.get("delta")
    )

    if delta is not None:
        if target_delta > 0:
            return delta > 0

        if target_delta < 0:
            return delta < 0

    right = _sf_right(row)

    if target_delta > 0:
        return right == "call"

    if target_delta < 0:
        return right == "put"

    return False


def _sf_general_rank(row):
    delta = _sf_number(
        row.get("delta")
    )

    absolute_delta = (
        abs(delta)
        if delta is not None
        else 0.0
    )

    spread_pct = _sf_spread_pct(
        row
    )

    spread_penalty = min(
        spread_pct
        if spread_pct is not None
        else 1.0,
        1.0,
    )

    return (
        absolute_delta
        + 0.1
        * _sf_liquidity_score(row)
        - spread_penalty
    )


def _sf_candidate_rank(
    row,
    target_delta,
):
    delta = _sf_number(
        row.get("delta")
    )

    if delta is None:
        delta_score = 0.0
    else:
        delta_distance = abs(
            delta
            - target_delta
        )

        delta_score = (
            1.0
            - min(
                delta_distance,
                1.0,
            )
        )

    spread_pct = _sf_spread_pct(
        row
    )

    spread_penalty = min(
        spread_pct
        if spread_pct is not None
        else 1.0,
        1.0,
    )

    direction_bonus = (
        1.0
        if _sf_direction_matches(
            row,
            target_delta,
        )
        else -10.0
    )

    return (
        direction_bonus
        + 3.0 * delta_score
        + 0.1
        * _sf_liquidity_score(row)
        - spread_penalty
    )


def _sf_hard_filter_rows(
    source_rows,
):
    rejection_counts = {
        "dte_outside_7_90": 0,
        "missing_moneyness_inputs": 0,
        "moneyness_outside_080_120": 0,
        "quote_incomplete": 0,
        "spread_above_015": 0,
        "open_interest_below_100": 0,
        "volume_below_1": 0,
    }

    eligible_rows = []

    for row in source_rows:
        dte = _sf_number(
            row.get("dte")
        )

        if (
            dte is None
            or dte
            < SIGNALFORGE_MIN_DTE
            or dte
            > SIGNALFORGE_MAX_DTE
        ):
            rejection_counts[
                "dte_outside_7_90"
            ] += 1
            continue

        strike = _sf_number(
            row.get("strike")
        )

        underlying_price = (
            _sf_number(
                row.get(
                    "underlying_price"
                )
            )
        )

        if (
            strike is None
            or underlying_price is None
            or underlying_price <= 0
        ):
            rejection_counts[
                "missing_moneyness_inputs"
            ] += 1
            continue

        moneyness = (
            strike
            / underlying_price
        )

        if (
            moneyness
            < SIGNALFORGE_MIN_MONEYNESS
            or moneyness
            > SIGNALFORGE_MAX_MONEYNESS
        ):
            rejection_counts[
                "moneyness_outside_080_120"
            ] += 1
            continue

        bid = _sf_number(
            row.get("bid")
        )

        ask = _sf_number(
            row.get("ask")
        )

        if (
            bid is None
            or ask is None
            or bid < 0
            or ask <= 0
            or ask < bid
        ):
            rejection_counts[
                "quote_incomplete"
            ] += 1
            continue

        spread_pct = (
            _sf_spread_pct(row)
        )

        if (
            spread_pct is None
            or spread_pct
            > SIGNALFORGE_MAX_SPREAD_PCT
        ):
            rejection_counts[
                "spread_above_015"
            ] += 1
            continue

        open_interest = (
            _sf_number(
                row.get(
                    "open_interest"
                )
            )
        )

        if (
            open_interest is None
            or open_interest
            < SIGNALFORGE_MIN_OPEN_INTEREST
        ):
            rejection_counts[
                "open_interest_below_100"
            ] += 1
            continue

        volume = _sf_number(
            row.get("volume")
        )

        if (
            volume is None
            or volume
            < SIGNALFORGE_MIN_VOLUME
        ):
            rejection_counts[
                "volume_below_1"
            ] += 1
            continue

        eligible_rows.append(row)

    rejection_counts = {
        key: value
        for key, value
        in rejection_counts.items()
        if value
    }

    return (
        eligible_rows,
        rejection_counts,
    )


def _sf_retain_symbol_rows(
    symbol,
    source_rows,
    target_delta,
):
    (
        eligible_rows,
        rejection_counts,
    ) = _sf_hard_filter_rows(
        source_rows
    )

    general_rows = sorted(
        eligible_rows,
        key=_sf_general_rank,
        reverse=True,
    )

    general_selected = (
        general_rows[
            :SIGNALFORGE_GENERAL_LIMIT
        ]
    )

    directional_pool = [
        row
        for row in eligible_rows
        if _sf_direction_matches(
            row,
            target_delta,
        )
    ]

    directional_rows = sorted(
        directional_pool,
        key=lambda row: (
            _sf_candidate_rank(
                row,
                target_delta,
            )
        ),
        reverse=True,
    )

    directional_selected = (
        directional_rows[
            :SIGNALFORGE_DIRECTIONAL_LIMIT
        ]
    )

    retained_rows = []
    retained_symbols = set()

    general_symbols = {
        _sf_contract_symbol(row)
        for row in general_selected
    }

    directional_symbols = {
        _sf_contract_symbol(row)
        for row in directional_selected
    }

    for row in (
        general_selected
        + directional_selected
    ):
        contract_symbol = (
            _sf_contract_symbol(row)
        )

        if not contract_symbol:
            continue

        if (
            contract_symbol
            in retained_symbols
        ):
            continue

        retained_symbols.add(
            contract_symbol
        )

        retained_rows.append(row)

    expiration_count = len({
        str(
            row.get("expiration")
            or ""
        )[:10]
        for row in retained_rows
        if row.get("expiration")
    })

    right_counts = {}

    for row in retained_rows:
        right = _sf_right(row)

        right_counts[right] = (
            right_counts.get(
                right,
                0,
            )
            + 1
        )

    manifest = {
        "symbol": symbol,
        "target_delta": (
            target_delta
        ),
        "source_chain_row_count": len(
            source_rows
        ),
        "hard_filter_pass_count": len(
            eligible_rows
        ),
        "rejection_counts": (
            rejection_counts
        ),
        "general_selected_count": len(
            general_selected
        ),
        "directional_pool_count": len(
            directional_pool
        ),
        "directional_selected_count": len(
            directional_selected
        ),
        "general_directional_overlap_count": len(
            general_symbols
            & directional_symbols
        ),
        "final_retained_count": len(
            retained_rows
        ),
        "expiration_count": (
            expiration_count
        ),
        "right_counts": (
            right_counts
        ),
    }

    return (
        retained_rows,
        manifest,
    )


def _sf_apply_retention(
    source_rows,
):
    grouped_rows = {}

    for row in source_rows:
        symbol = str(
            row.get(
                "underlying_symbol"
            )
            or ""
        ).strip().upper()

        if not symbol:
            continue

        grouped_rows.setdefault(
            symbol,
            [],
        ).append(row)

    retained_rows = []
    symbol_manifests = []

    for symbol in sorted(
        grouped_rows
    ):
        target_delta = (
            SIGNALFORGE_TARGET_DELTAS_BY_SYMBOL.get(
                symbol
            )
        )

        if target_delta is None:
            raise RuntimeError(
                "Missing target delta for "
                + symbol
            )

        (
            symbol_rows,
            symbol_manifest,
        ) = _sf_retain_symbol_rows(
            symbol,
            grouped_rows[symbol],
            float(target_delta),
        )

        retained_rows.extend(
            symbol_rows
        )

        symbol_manifests.append(
            symbol_manifest
        )

    manifest = {
        "adapter_type": (
            "signalforge_quantconnect_"
            "option_retention"
        ),
        "artifact_type": (
            "signalforge_quantconnect_"
            "option_retention_manifest"
        ),
        "policy_version": (
            SIGNALFORGE_RETENTION_POLICY_VERSION
        ),
        "hard_filter_contract": {
            "minimum_dte": (
                SIGNALFORGE_MIN_DTE
            ),
            "maximum_dte": (
                SIGNALFORGE_MAX_DTE
            ),
            "minimum_moneyness": (
                SIGNALFORGE_MIN_MONEYNESS
            ),
            "maximum_moneyness": (
                SIGNALFORGE_MAX_MONEYNESS
            ),
            "maximum_spread_pct": (
                SIGNALFORGE_MAX_SPREAD_PCT
            ),
            "minimum_open_interest": (
                SIGNALFORGE_MIN_OPEN_INTEREST
            ),
            "minimum_volume": (
                SIGNALFORGE_MIN_VOLUME
            ),
        },
        "general_limit": (
            SIGNALFORGE_GENERAL_LIMIT
        ),
        "directional_limit": (
            SIGNALFORGE_DIRECTIONAL_LIMIT
        ),
        "source_row_count": len(
            source_rows
        ),
        "retained_row_count": len(
            retained_rows
        ),
        "symbol_manifests": (
            symbol_manifests
        ),
    }

    return (
        retained_rows,
        manifest,
    )
'''


def sha256_text(
    text: str,
) -> str:
    return hashlib.sha256(
        text.encode("utf-8")
    ).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--input",
        required=True,
    )

    parser.add_argument(
        "--output",
        required=True,
    )

    parser.add_argument(
        "--symbol",
        required=True,
    )

    parser.add_argument(
        "--target-delta",
        required=True,
        type=float,
    )

    args = parser.parse_args()

    input_path = Path(
        args.input
    )

    output_path = Path(
        args.output
    )

    source = input_path.read_text(
        encoding="utf-8-sig"
    )

    required_markers = [
        "qb.option_chain(",
        (
            "SIGNALFORGE_QUOTE_AWARE_"
            "OPTION_CHAIN_ZIP_BASE64_PART"
        ),
        (
            "signalforge_quantconnect_"
            "quote_aware_option_chain_snapshot"
        ),
    ]

    missing_markers = [
        marker
        for marker in required_markers
        if marker not in source
    ]

    if missing_markers:
        raise RuntimeError(
            "Input is not the expected "
            "quote-aware Research script. "
            f"Missing markers: "
            f"{missing_markers}"
        )

    if (
        "SIGNALFORGE_RETENTION_POLICY_VERSION"
        in source
    ):
        raise RuntimeError(
            "Input script already contains "
            "retention logic."
        )

    snapshot_match = re.search(
        r"(?m)^(?P<indent>[ \t]*)"
        r"snapshot\s*=\s*\{",
        source,
    )

    if snapshot_match is None:
        raise RuntimeError(
            "Could not locate snapshot "
            "construction."
        )

    indent = snapshot_match.group(
        "indent"
    )

    target_delta_map = {
        str(
            args.symbol
        ).strip().upper(): (
            float(
                args.target_delta
            )
        )
    }

    retention_code = (
        RETENTION_TEMPLATE
        .replace(
            "__POLICY_VERSION__",
            POLICY_VERSION,
        )
        .replace(
            "__TARGET_DELTA_MAP__",
            repr(
                target_delta_map
            ),
        )
    )

    retention_code = (
        textwrap.dedent(
            retention_code
        ).strip()
    )

    if indent:
        retention_code = (
            textwrap.indent(
                retention_code,
                indent,
            )
        )

    replacement = (
        retention_code
        + "\n\n"
        + indent
        + (
            "rows, retention_manifest = "
            "_sf_apply_retention(rows)\n"
        )
        + indent
        + (
            'print("SIGNALFORGE_OPTION_'
            'RETENTION_MANIFEST " '
            '+ json.dumps('
            'retention_manifest, '
            'sort_keys=True))\n'
        )
        + indent
        + "snapshot = {\n"
        + indent
        + "    "
        + (
            '"retention_manifest": '
            "retention_manifest,"
        )
    )

    patched = (
        source[
            :snapshot_match.start()
        ]
        + replacement
        + source[
            snapshot_match.end()
        :]
    )

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    output_path.write_text(
        patched,
        encoding="utf-8",
        newline="\n",
    )

    report = {
        "adapter_type": (
            "stage41e15_quote_aware_"
            "research_retention_patcher"
        ),
        "artifact_type": (
            "signalforge_quote_aware_"
            "research_retention_patch"
        ),
        "policy_version": (
            POLICY_VERSION
        ),
        "input_path": str(
            input_path
        ),
        "output_path": str(
            output_path
        ),
        "symbol": (
            args.symbol.upper()
        ),
        "target_delta": (
            args.target_delta
        ),
        "input_sha256": (
            sha256_text(source)
        ),
        "output_sha256": (
            sha256_text(patched)
        ),
        "retention_marker_count": (
            patched.count(
                "SIGNALFORGE_RETENTION_"
                "POLICY_VERSION"
            )
        ),
        "retention_manifest_marker_count": (
            patched.count(
                "SIGNALFORGE_OPTION_"
                "RETENTION_MANIFEST"
            )
        ),
        "is_ready": True,
    }

    report_path = (
        output_path.parent
        / (
            "signalforge_stage41e15_"
            "retention_patch.json"
        )
    )

    report_path.write_text(
        json.dumps(
            report,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    print(
        "\n--- Stage 41E15 retained "
        "Research-script patch ---"
    )

    print(
        json.dumps(
            report,
            indent=2,
            sort_keys=True,
        )
    )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
