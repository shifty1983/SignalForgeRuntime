from signalforge.engines.execution.historical_outcome_observability import OutcomeObservabilityPolicy, classify_existing_row

def test_crossed_or_invalid_bid_ask_is_named_exclusion():
    r=classify_existing_row({'data_state':'partial_bid_ask_quote_missing'},policy=OutcomeObservabilityPolicy())
    assert r['observability_category']=='invalid_or_crossed_bid_ask_quote'
    assert r['training_eligible'] is False
