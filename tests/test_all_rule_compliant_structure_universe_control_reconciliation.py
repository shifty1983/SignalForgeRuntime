from signalforge.backtesting.all_rule_compliant_structure_universe_control_reconciliation import (
    economic_leg_token,
    economic_structure_signature,
)


def leg(symbol, action=None, role=None, quantity=1):
    return {"option_symbol": symbol, "action": action, "role": role, "quantity": quantity}


def test_signature_is_order_independent():
    left = [leg("SPY C1", "buy"), leg("SPY C2", "sell")]
    right = list(reversed(left))
    assert economic_structure_signature(left) == economic_structure_signature(right)


def test_role_metadata_does_not_change_identity_when_action_matches():
    a = [leg("SPY C1", "buy", "long_call")]
    b = [leg("SPY C1", "buy", "long_leg")]
    assert economic_structure_signature(a) == economic_structure_signature(b)


def test_action_is_inferred_from_role():
    assert economic_leg_token(leg("SPY C1", None, "long_call")).startswith("buy:1:")
    assert economic_leg_token(leg("SPY C2", None, "short_call")).startswith("sell:1:")


def test_symbol_spaces_and_case_are_normalized():
    assert economic_leg_token(leg(" spy  240101c00100000 ", "BUY")) == "buy:1:SPY240101C00100000"


def test_quantity_sign_is_normalized():
    assert economic_leg_token(leg("SPY C1", "buy", quantity=-2)) == "buy:2:SPYC1"


def test_long_and_short_same_contract_remain_distinct():
    assert economic_leg_token(leg("SPY C1", "buy")) != economic_leg_token(leg("SPY C1", "sell"))


def test_windows_safe_install_handles_prior_interrupted_state(tmp_path):
    from signalforge.backtesting.all_rule_compliant_structure_universe_control_reconciliation import (
        _install_reconciled_structures,
    )

    parquet_root = tmp_path / "parquet"
    replacement = parquet_root / "structures_reconciled_tmp"
    structures_root = parquet_root / "structures"
    backup = parquet_root / "structures_pre_control_reconciliation"
    replacement.mkdir(parents=True)
    backup.mkdir(parents=True)
    (replacement / "new.parquet").write_bytes(b"new")
    (backup / "old.parquet").write_bytes(b"old")

    _install_reconciled_structures(
        replacement=replacement,
        structures_root=structures_root,
        backup=backup,
    )

    assert (structures_root / "new.parquet").read_bytes() == b"new"
    assert (backup / "old.parquet").read_bytes() == b"old"


def test_windows_safe_install_preserves_existing_export_as_backup(tmp_path):
    from signalforge.backtesting.all_rule_compliant_structure_universe_control_reconciliation import (
        _install_reconciled_structures,
    )

    parquet_root = tmp_path / "parquet"
    replacement = parquet_root / "structures_reconciled_tmp"
    structures_root = parquet_root / "structures"
    backup = parquet_root / "structures_pre_control_reconciliation"
    replacement.mkdir(parents=True)
    structures_root.mkdir(parents=True)
    (replacement / "new.parquet").write_bytes(b"new")
    (structures_root / "old.parquet").write_bytes(b"old")

    _install_reconciled_structures(
        replacement=replacement,
        structures_root=structures_root,
        backup=backup,
    )

    assert (structures_root / "new.parquet").read_bytes() == b"new"
    assert (backup / "old.parquet").read_bytes() == b"old"
