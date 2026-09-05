
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "1.0.391"

V1390_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1333_exact_two_file_stream_adapter_binding_v1390/"
    "forecast_v1333_exact_two_file_stream_adapter_binding_v1390.json"
)
V1388_MANIFEST_REL = Path(
    "artifacts/current_run/"
    "04_forecast_logical_combined_panel_sparse_target_reconciliation_v1388/"
    "logical_combined_calibration_panel_manifest_v1388.json"
)
V1333_REL = Path(
    "tools/workflow/forecasting/"
    "run_expanding_walk_forward_physical_forecast_calibration_v1333.py"
)

OUT_REL = Path(
    "artifacts/current_run/"
    "04_forecast_v1333_date_ordered_two_file_stream_adapter_build_v1391"
)
FUTURE_CALIBRATION_OUT_REL = Path(
    "artifacts/current_run/"
    "04_expanding_walk_forward_physical_forecast_calibration_logical_panel_v1392"
)

EPHEMERAL_NAME = (
    "run_expanding_walk_forward_physical_forecast_calibration_"
    "logical_two_file_v1391_ephemeral.py"
)
SYNTHETIC_EVIDENCE_NAME = (
    "logical_combined_calibration_panel_v1391_v1332_compat_evidence.json"
)

EXPECTED_V1333_SHA = (
    "67c320446a775b6e6edc97e3a948898ad81a95edc16df3ffbb67bc0525c719f9"
)

HELPER_SOURCE = r