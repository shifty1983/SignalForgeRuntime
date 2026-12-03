"""Exactly two frozen dates are permitted; unchanged accepted reconstruct calls."""
from __future__ import annotations
import argparse
import builtins
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[3]
BOUNDARY = ROOT / 'artifacts/current_run/522_validate_lossless_full_chain_storage_amendment_v100'
CORE = ROOT / 'tools/workflow/historical_replay/execute_bounded_stage02_to_stage13_recovery_canary_v102.py'
DESIGN = ROOT / 'artifacts/current_run/520_design_bulk_stage02_to_stage13_historical_recovery_v100'
GIB = 1024 ** 3


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--date', required=True, choices=('2024-02-15', '2026-08-21'))
    parser.add_argument('--attempt', required=True, choices=('1', '2'))
    args = parser.parse_args()
    out = BOUNDARY / '.work' / args.date / ('attempt_' + args.attempt)
    assert not out.exists(), 'Preserve interrupted attempt; never overwrite or auto retry.'
    out.mkdir(parents=True)
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / 'src'))
    spec = importlib.util.spec_from_file_location('accepted_storage_canary_core', CORE)
    core = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(core)
    core.OUT = out
    assert core.sha(CORE) == 'd9227c5dfe8d9397837c6cbe76150d1ebcffe8b8f6ce8a4ea24e9b88cd108a66'
    selection = next(json.loads(line) for line in (DESIGN / 'frozen_reconstruction_call_inputs_v100.jsonl').read_text().splitlines() if json.loads(line)['decision_date'] == args.date)
    expected = core.read(DESIGN / 'protected_authority_hashes_v100.json')['before']
    inputs = core.read(DESIGN / 'required_physical_input_sha_inventory_v100.json')
    for name in selection['metadata']:
        path = core.CP / args.date / name
        core.protect(path, expected[core.rel(path)])
    for field in ('stage02_path', 'accepted_forecast_path', 'historical_surface_path'):
        path = ROOT / selection['historical_manifest_record'][field]
        core.protect(path, inputs[core.rel(path)])
    registry = selection['binding']['multiplier_registry_binding']
    core.protect(ROOT / registry['path'], registry['sha256'])
    for name in ('artifacts/current_run/01_state/asset_behavior/historical/signalforge_historical_asset_behavior_rows.jsonl', 'artifacts/current_run/191_historical_forecast_drawdown_overlay_v100/drawdown_overlay.jsonl', 'data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/market_price/signalforge_qc_replay_market_price_behavior_input.json'):
        core.protect(ROOT / name, expected[name])
    snapshots = {x['sha256']: ROOT / x['path'] for x in core.read(core.AUTH / 'source_snapshots_manifest_v100.json')}
    for digest, path in snapshots.items():
        core.protect(path, digest)

    def guard(event, arguments):
        if event.startswith('socket.') or event in ('subprocess.Popen', 'os.system', 'os.remove', 'os.rmdir'):
            raise RuntimeError('Worker prohibited operation: ' + event)
        targets = []
        if event == 'open' and not isinstance(arguments[0], int):
            mode, flags = arguments[1:]
            if (mode and any(c in mode for c in 'wax+')) or (flags and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)):
                targets = [arguments[0]]
        elif event in ('os.mkdir', 'os.chmod', 'os.utime'):
            targets = [arguments[0]]
        elif event == 'os.rename':
            targets = arguments[:2]
        for path in targets:
            if not Path(path).resolve().is_relative_to(out):
                raise RuntimeError('Worker write outside own date: ' + str(path))
    sys.addaudithook(guard)
    original_open, original_io_open = builtins.open, io.open
    written = 0

    class BoundedWriter:
        def __init__(self, stream):
            self.stream = stream
        def __getattr__(self, name):
            return getattr(self.stream, name)
        def __enter__(self):
            return self
        def __exit__(self, *arguments):
            return self.stream.__exit__(*arguments)
        def write(self, data):
            nonlocal written
            result = 0
            for offset in range(0, len(data), 262144):
                piece = data[offset:offset + 262144]
                # Exact UTF-8 length plus a conservative CR per newline bounds
                # both explicit LF and Windows default newline translation.
                upper = len(piece.encode(self.stream.encoding or 'utf-8')) + piece.count('\n') if isinstance(piece, str) else len(piece)
                if written + upper > 4 * GIB or shutil.disk_usage(out).free < 75 * GIB + upper:
                    raise RuntimeError('PROTECTIVE_STOP_WORKER_BYTE_BUDGET_OR_75_GIB_RESERVE')
                result += self.stream.write(piece)
                written += upper
            return result
    def wrap_open(function):
        def bounded(file, mode='r', *arguments, **keywords):
            stream = function(file, mode, *arguments, **keywords)
            if any(c in mode for c in 'wax+'):
                return BoundedWriter(stream)
            return stream
        return bounded
    # Do not alter serialization: underlying original text streams still own
    # encoding/newline behavior. Only chunking and conservative admission change.
    builtins.open, io.open = wrap_open(original_open), wrap_open(original_io_open)
    core.load_source('signalforge.engines.forecasting.history_from_daily_state', snapshots['9bbf1a8c0da0185e4e6249f4bab70bab2402e069e8c8848fe8179d82c92553c6'], '9bbf1a8c0da0185e4e6249f4bab70bab2402e069e8c8848fe8179d82c92553c6')
    core.load_source('signalforge.engines.forecasting.historical_corrected_forecast_resolver_v100', snapshots['fade199fee1b3ef80191b59ae4495346c8cc0c55a088e24dee88f9d7d912fe8b'], 'fade199fee1b3ef80191b59ae4495346c8cc0c55a088e24dee88f9d7d912fe8b')
    prepare = core.prepare_function(snapshots)
    for replay in (1, 2):
        core.reconstruct(selection, replay, snapshots, prepare)
    hashes = [{p.name: core.sha(p) for p in (out / f'replay_{i}' / args.date).iterdir() if p.suffix == '.jsonl' or p.name.endswith('.jsonl.zst')} for i in (1, 2)]
    assert hashes[0] == hashes[1], 'Unexpected/mismatched two-pass payload'
    assert all(core.sha(ROOT / name) == value for name, value in core.PROTECTED.items())
    builtins.open, io.open = original_open, original_io_open
    core.write(out / 'worker_result_v100.json', {'decision_date': args.date, 'is_ready': True, 'reconstruction_core_sha256': core.sha(CORE), 'stage12_exact_parity': True, 'stage13_exact_parity': True, 'deterministic_replay': True, 'payload_hashes': hashes[0], 'results': core.RESULTS, 'protected_hashes': core.PROTECTED, 'conservative_write_upper_bytes': written, 'write_admission_budget_gib': 4, 'hard_floor_gib': 70, 'reserve_gib': 5})


if __name__ == '__main__':
    main()
