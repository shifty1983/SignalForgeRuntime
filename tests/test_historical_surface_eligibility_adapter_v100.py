from signalforge.runtime.historical_replay.historical_surface_eligibility_adapter_v100 import classify_surface, classify_construction


def surface(**updates):
    row = {"symbol": "A", "atm_iv_30d": 0.2, "skew_25delta": 0.0, "atm_term_slope": 0.0}
    row.update(updates)
    return row


def test_complete_surface_and_zero_values_are_valid():
    assert classify_surface(surface())["surface_complete"]


def test_partial_surface_is_explicitly_incomplete():
    result = classify_surface(surface(atm_term_slope=None))
    assert not result["surface_complete"]
    assert "scenario_atm_term_slope_per_year" in result["missing_fields"]


def test_each_required_field_missing_is_reported():
    for field, raw in (("atm_iv_30d", None), ("skew_25delta", None), ("atm_term_slope", None)):
        assert not classify_surface(surface(**{field: raw}))["surface_complete"]


def test_invalid_zero_atm_iv_is_not_complete():
    assert not classify_surface(surface(atm_iv_30d=0.0))["surface_complete"]


def test_multiple_dates_use_same_contract():
    rows = classify_construction(
        decision_date="2022-06-15",
        construction_rows=[{"candidate_key": "k", "symbol": "A", "operator_id": "op"}],
        surface_rows=[surface()],
    )
    assert rows[0]["valuation_disposition"] == "VALUATION_ELIGIBLE"


def test_missing_symbol_preserves_construction_and_blocks_valuation():
    rows = classify_construction(
        decision_date="2024-06-24",
        construction_rows=[{"candidate_key": "k", "symbol": "B", "operator_id": "op"}],
        surface_rows=[],
    )
    assert rows[0]["construction_valid"]
    assert rows[0]["valuation_disposition"] == "VALID_CONSTRUCTION_BUT_CURRENTLY_NON_VALUATABLE"
