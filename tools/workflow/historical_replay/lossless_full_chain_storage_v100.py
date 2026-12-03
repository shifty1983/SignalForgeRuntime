"""Additive archive/receipt resolver; existing readers and producers are unchanged."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import zstandard as zstd

GIB = 1024 ** 3
CHUNK = 1024 ** 2
LIVE_BUDGET_ROOT = None
LIVE_BUDGET_BYTES = None
OBSERVED_LIVE_PEAK_BYTES = 0
NAMESPACE_BYTE_ENVELOPES = {}


def register_namespace_budget(root, maximum_bytes):
    root = Path(root).resolve()
    assert maximum_bytes > 0
    NAMESPACE_BYTE_ENVELOPES[root] = maximum_bytes


def sha(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while data := stream.read(CHUNK):
            value.update(data)
    return value.hexdigest()


def checked_path(path, root):
    path, root = Path(path).absolute(), Path(root).resolve()
    assert path.resolve().is_relative_to(root) and path.resolve() != root, 'Outside owned boundary or root deletion'
    for parent in [path, *path.parents]:
        if parent.exists():
            info = parent.lstat()
            assert not parent.is_symlink() and not (getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT), 'Reparse-point path prohibited'
        if parent == root:
            break
    return path


def check_space(path, incoming=0, free_override=None):
    global OBSERVED_LIVE_PEAK_BYTES
    if LIVE_BUDGET_ROOT is not None and free_override is None:
        live = sum(p.stat().st_size for p in Path(LIVE_BUDGET_ROOT).rglob('*') if p.is_file())
        OBSERVED_LIVE_PEAK_BYTES = max(OBSERVED_LIVE_PEAK_BYTES, live + incoming)
        if live + incoming > LIVE_BUDGET_BYTES:
            raise RuntimeError('OWNED_NAMESPACE_PEAK_BYTE_ENVELOPE_EXCEEDED')
    for root, maximum in NAMESPACE_BYTE_ENVELOPES.items():
        if Path(path).resolve().is_relative_to(root):
            existing = sum(p.stat().st_size for p in root.rglob('*') if p.is_file())
            if existing + incoming > maximum:
                raise RuntimeError('AGGREGATE_NAMESPACE_BYTE_ENVELOPE_EXCEEDED')
    free = shutil.disk_usage(path).free if free_override is None else free_override
    if free - incoming < 75 * GIB:
        raise RuntimeError('DISK_70_PLUS_5_GIB_PROTECTIVE_STOP')


class BudgetWriter:
    def __init__(self, stream, volume, maximum_bytes, progress_callback=None):
        self.stream, self.volume, self.maximum_bytes = stream, volume, maximum_bytes
        self.progress_callback = progress_callback
        self.written = 0
    def write(self, data):
        for offset in range(0, len(data), CHUNK):
            piece = data[offset:offset + CHUNK]
            if self.written + len(piece) > self.maximum_bytes:
                raise RuntimeError('ARTIFACT_BYTE_ENVELOPE_EXCEEDED')
            check_space(self.volume, len(piece))
            self.stream.write(piece)
            self.stream.flush()
            self.written += len(piece)
            if self.progress_callback is not None:
                self.progress_callback(self.written)
        return len(data)


def decoded_digest(path, maximum_bytes):
    value, count = hashlib.sha256(), 0
    with Path(path).open('rb') as stream, zstd.ZstdDecompressor().stream_reader(stream) as reader:
        while data := reader.read(CHUNK):
            count += len(data)
            if count > maximum_bytes:
                raise RuntimeError('DECODE_SIZE_LIMIT_EXCEEDED')
            value.update(data)
    return value.hexdigest(), count


def archive(source, target, raw_sha, maximum_bytes, *, progress_callback=None):
    source, target = Path(source), Path(target)
    assert sha(source) == raw_sha
    raw_size = source.stat().st_size
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open('rb') as stream, target.open('xb') as destination:
        sink = BudgetWriter(destination, target.parent, maximum_bytes, progress_callback=progress_callback)
        zstd.ZstdCompressor(level=3).copy_stream(stream, sink, read_size=CHUNK, write_size=CHUNK)
        destination.flush()
        os.fsync(destination.fileno())
    observed, size = decoded_digest(target, raw_size)
    assert observed == raw_sha and size == raw_size
    return {'raw_sha256': raw_sha, 'raw_bytes': raw_size, 'stored_sha256': sha(target), 'stored_bytes': target.stat().st_size, 'codec': 'zstd', 'codec_version': zstd.__version__, 'level': 3, 'stored_to_raw_ratio': target.stat().st_size / max(1, raw_size), 'physical_archive': target.name}


def atomic_json(path, value):
    path = Path(path)
    temporary = path.with_suffix(path.suffix + '.tmp')
    payload = json.dumps(value, sort_keys=True, indent=2) + '\n'
    check_space(path.parent, len(payload.encode('utf-8')))
    with temporary.open('w', encoding='utf-8', newline='\n') as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def verify_bundle(bundle, expected_manifest, expected_date):
    bundle = Path(bundle)
    receipt = json.loads((bundle / 'acceptance_receipt.json').read_text())
    assert receipt['manifest_sha256'] == expected_manifest and receipt['decision_date'] == expected_date
    assert all(receipt['required_checks'].values()), 'Unproven acceptance prerequisite'
    for logical, record in receipt['artifacts'].items():
        physical = checked_path(bundle / record['physical_archive'], bundle)
        assert sha(physical) == record['stored_sha256']
        observed, count = decoded_digest(physical, record['raw_bytes'])
        assert observed == record['raw_sha256'] and count == record['raw_bytes']
    return receipt


def promote(staging, accepted, manifest, date):
    staging, accepted = Path(staging), Path(accepted)
    assert not accepted.exists(), 'Immutable generation cannot be overwritten'
    assert staging.stat().st_dev == accepted.parent.stat().st_dev, 'Cross-volume promotion prohibited'
    verify_bundle(staging, manifest, date)
    os.rename(staging, accepted)
    return verify_bundle(accepted, manifest, date)


def commit_checkpoint(ledger, accepted, manifest, date):
    receipt = verify_bundle(accepted, manifest, date)
    current = json.loads(Path(ledger).read_text()) if Path(ledger).exists() else {'generation': 0, 'dates': {}}
    existing = current['dates'].get(date)
    if existing and existing['state'] == 'COMPLETE_ACCEPTED':
        assert existing['receipt_sha256'] == sha(Path(accepted) / 'acceptance_receipt.json')
        return current
    current['generation'] += 1
    current['dates'][date] = {'state': 'COMPLETE_ACCEPTED', 'bundle': str(Path(accepted).resolve()), 'receipt_sha256': sha(Path(accepted) / 'acceptance_receipt.json'), 'manifest_sha256': manifest, 'checks': receipt['required_checks']}
    atomic_json(ledger, current)
    return current


def materialize(bundle, logical, destination, manifest, date):
    # Explicit resolver for plain-file consumers. Do not silently pass .zst to
    # Path.open readers or reinterpret logical historical provenance labels.
    bundle, destination = Path(bundle), Path(destination)
    receipt = json.loads((bundle / 'acceptance_receipt.json').read_text())
    assert receipt['manifest_sha256'] == manifest and receipt['decision_date'] == date
    record = receipt['artifacts'][logical]
    archive_path = checked_path(bundle / record['physical_archive'], bundle)
    assert sha(archive_path) == record['stored_sha256']
    assert destination.name == Path(logical).name, 'Preserve raw logical filename'
    destination.parent.mkdir(parents=True, exist_ok=True)
    with archive_path.open('rb') as stream, destination.open('xb') as output:
        sink = BudgetWriter(output, destination.parent, record['raw_bytes'])
        zstd.ZstdDecompressor().copy_stream(stream, sink, read_size=CHUNK, write_size=CHUNK)
        output.flush()
        os.fsync(output.fileno())
    assert destination.stat().st_size == record['raw_bytes'] and sha(destination) == record['raw_sha256']
    return destination


def materialize_record(archive_path, destination, raw_sha, raw_bytes, *, maximum_bytes=None,
                       progress_callback=None):
    """Materialize one hash-bound Zstd record for plain-file consumers."""
    archive_path, destination = Path(archive_path), Path(destination)
    decoded, decoded_bytes = decoded_digest(archive_path, raw_bytes)
    if decoded != raw_sha or decoded_bytes != raw_bytes:
        raise RuntimeError("ARCHIVE_DECODED_IDENTITY_MISMATCH")
    if destination.exists() or destination.is_symlink():
        raise RuntimeError("MATERIALIZATION_DESTINATION_ALREADY_EXISTS")
    destination.parent.mkdir(parents=True, exist_ok=True)
    pending = destination.with_name(destination.name + ".pending." + os.urandom(6).hex())
    try:
        with archive_path.open("rb") as source, pending.open("xb") as output:
            sink = BudgetWriter(output, pending.parent, maximum_bytes if maximum_bytes is not None else raw_bytes,
                                progress_callback=progress_callback)
            zstd.ZstdDecompressor().copy_stream(source, sink, read_size=CHUNK, write_size=CHUNK)
            output.flush()
            os.fsync(output.fileno())
        if pending.stat().st_size != raw_bytes or sha(pending) != raw_sha:
            raise RuntimeError("MATERIALIZED_FILE_IDENTITY_MISMATCH")
        os.replace(pending, destination)
        return destination
    except Exception:
        # Keep incomplete pending bytes as explicit recovery evidence.
        raise


def cleanup_verified_scratch(scratch, owned_root, ledger, accepted, manifest, date, evidence_map):
    scratch = checked_path(scratch, owned_root)
    assert '.work' in scratch.parts, 'Only explicitly owned scratch can be cleaned'
    state = json.loads(Path(ledger).read_text())['dates'][date]
    assert state['state'] == 'COMPLETE_ACCEPTED'
    assert state['receipt_sha256'] == sha(Path(accepted) / 'acceptance_receipt.json')
    receipt = verify_bundle(accepted, manifest, date)
    # Each removed byte must have a matching durable archive, or a validated
    # immutable duplicate/reference covered by the accepted receipt.
    permitted = {r['raw_sha256'] for r in receipt['artifacts'].values()} | set(receipt.get('verified_reference_hashes', []))
    files = [p for p in scratch.rglob('*') if p.is_file()]
    assert {str(p.relative_to(scratch)) for p in files} == set(evidence_map), 'Unexpected scratch cannot be discarded'
    for path in files:
        checked_path(path, owned_root)
        key = str(path.relative_to(scratch))
        assert evidence_map[key] in permitted and sha(path) == evidence_map[key]
    # All proofs precede any unlink. Existing authorities never lie in owned_root.
    removed = []
    for path in files:
        removed.append(str(path.relative_to(scratch)))
        path.unlink()
    for directory in sorted((p for p in scratch.rglob('*') if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        checked_path(directory, owned_root).rmdir()
    scratch.rmdir()
    check_space(owned_root)
    return removed
