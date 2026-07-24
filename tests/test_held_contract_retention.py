from signalforge.engines.execution.held_contract_retention import (
    candidate_from_common_date_row,
    choose_preferred_candidate,
    contract_key,
    validate_common_date_against_legs,
)


def test_exact_target_candidate_is_accepted():
    candidate = candidate_from_common_date_row(
        {
            "layer_id": "L01_raw_or_source_raw",
            "target_common_complete": "True",
            "nearest_complete_after": "2024-01-15",
            "nearest_complete_after_days": "0",
        },
        target_date="2024-01-15",
        maximum_forward_days=10,
    )
    assert candidate is not None
    assert candidate.quote_date == "2024-01-15"
    assert candidate.forward_days == 0
    assert candidate.target_exact is True


def test_forward_window_is_strictly_bounded():
    accepted = candidate_from_common_date_row(
        {
            "layer_id": "L02_raw_or_source_raw",
            "target_common_complete": "False",
            "nearest_complete_after": "2024-01-25",
            "nearest_complete_after_days": "10",
        },
        target_date="2024-01-15",
        maximum_forward_days=10,
    )
    rejected = candidate_from_common_date_row(
        {
            "layer_id": "L02_raw_or_source_raw",
            "target_common_complete": "False",
            "nearest_complete_after": "2024-01-26",
            "nearest_complete_after_days": "11",
        },
        target_date="2024-01-15",
        maximum_forward_days=10,
    )
    assert accepted is not None
    assert rejected is None


def test_preferred_candidate_uses_earliest_date_then_layer_order():
    first = candidate_from_common_date_row(
        {"layer_id": "L07", "nearest_complete_after": "2024-01-17", "nearest_complete_after_days": "2"},
        target_date="2024-01-15",
        maximum_forward_days=10,
    )
    second = candidate_from_common_date_row(
        {"layer_id": "L02", "nearest_complete_after": "2024-01-17", "nearest_complete_after_days": "2"},
        target_date="2024-01-15",
        maximum_forward_days=10,
    )
    third = candidate_from_common_date_row(
        {"layer_id": "L01", "nearest_complete_after": "2024-01-18", "nearest_complete_after_days": "3"},
        target_date="2024-01-15",
        maximum_forward_days=10,
    )
    chosen = choose_preferred_candidate(
        [first, second, third],
        layer_order={"L01": 0, "L02": 1, "L07": 2},
    )
    assert chosen is not None
    assert chosen.layer_id == "L02"
    assert chosen.forward_days == 2


def test_quote_date_must_not_exceed_earliest_expiration():
    assert validate_common_date_against_legs(
        quote_date="2024-01-20",
        target_date="2024-01-15",
        expirations=["2024-01-20", "2024-02-16"],
        maximum_forward_days=10,
    )
    assert not validate_common_date_against_legs(
        quote_date="2024-01-21",
        target_date="2024-01-15",
        expirations=["2024-01-20", "2024-02-16"],
        maximum_forward_days=10,
    )


def test_contract_key_normalizes_strike_and_right():
    assert contract_key("spy", "2024-06-21T00:00:00", "500.000", "C") == "SPY|2024-06-21|500|call"
