"""Owner contract for date/policy realized outcome partitions."""

OUTCOME_SCHEMA_VERSION = "1.0.0"
OUTCOME_GRAIN = ("decision_date", "candidate_key", "horizon_days", "outcome_policy_id")
OUTCOME_POLICY_IDS = (
    "HORIZON_TERMINAL_EXECUTABLE",
    "HORIZON_TERMINAL_MIDPOINT_CONTROL",
    "EXPIRATION_TERMINAL_EXECUTABLE",
)
