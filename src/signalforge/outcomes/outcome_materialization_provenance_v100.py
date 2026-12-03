"""Owner contract for immutable realized-outcome provenance records."""

PROVENANCE_SCHEMA_VERSION = "1.0.0"
PROVENANCE_REQUIRED_FIELDS = (
    "parent_freeze_sha256", "outcome_contract_sha256", "decision_date",
    "parent_row_count", "matched_parent_count", "raw_path_sha256",
    "policy_result_shas", "source_authorities", "materializer_version",
    "classification_counts", "completion_state",
)
