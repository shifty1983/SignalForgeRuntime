"""Owner contract for policy-independent realized future observations."""

RAW_PATH_SCHEMA_VERSION = "1.0.0"
RAW_PATH_GRAIN = ("decision_date", "candidate_key", "horizon_days", "observation_timestamp", "leg_identity")
RAW_PATH_COMPRESSION = "zstandard-jsonl"
