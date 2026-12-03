"""Actual acceptance/receipt bodies with tiny compressed full-chain fixtures."""
import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch
import zstandard as zstd

ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'src')]
from tools.workflow.historical_replay import production_immutable_reference_receipt_v100 as repair
from tools.workflow.historical_replay import capacity_capped_production_recovery_batch_v100 as b
from signalforge.runtime.storage_governance_v100 import sha,RetentionClass as RC
spec=importlib.util.spec_from_file_location('interface_fixture',ROOT/'tests/test_batch_lifecycle_acceptance_interface_v100.py')
old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
old.EVIDENCE=ROOT/'artifacts/current_run/540_repair_immutable_chain_receipt_v100/unit_fixtures'


def fixture():
    f=old.Fixture(repair.ImmutableReferenceQualifiedLifecycle)
    chain=f.first/'historical_option_chain.jsonl';chain.write_bytes(b'fixture\n');f.register(chain)
    source=f.root/'historical_chain.zst';source.write_bytes(zstd.ZstdCompressor().compress(chain.read_bytes()))
    f.selection['historical_manifest_record']={'stage02_path':source.relative_to(ROOT).as_posix(),
        'expected_stage12_sha256':sha(f.first/'valuation_stage08_12.jsonl'),
        'expected_stage13_sha256':sha(f.first/'pareto_dispositions.jsonl')}
    f.selection['binding']['stage06_chain_storage_mode']='raw_JSONL'
    f.frozen_selection=lambda *a:f.selection
    snapshot=f.snapshot
    def state():
        result=snapshot();result['leases'][f.lease]['permit']={};return result
    f.snapshot=state
    f.g.bind_reference_keeper=lambda *a:None
    f.store=repair.base.load_bound(repair.base.STORE,repair.base.STORE_SHA,'_receipt_unit_store')
    f.validate_receipt=types.MethodType(repair.ImmutableReferenceQualifiedLifecycle.validate_receipt,f)
    def archive(path,target,cap):
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(zstd.ZstdCompressor().compress(path.read_bytes()))
        rec={'raw_sha256':sha(path),'raw_bytes':path.stat().st_size,'stored_sha256':sha(target),
            'physical_archive':target.name,'codec':'zstd'}
        f.registry[str(path)].update(storage_class=RC.REQUIRED_ACCEPTED_EVIDENCE,stored_sha256=rec['stored_sha256'])
        return rec,str(path)
    f.archive=archive
    original=f.publish
    def publish(staging,accepted,date,*,inject):
        f.validate_receipt(staging,date)
        return original(staging,accepted,date,inject=inject)
    f.publish=publish
    return f


class ReceiptTests(unittest.TestCase):
    def accept(self,linked=False):
        f=fixture();c=f.controller()
        if linked:c.m['plan']['permit']['failed_worker_source']={'synthetic':'verified by import tests'}
        with patch.dict(f.method.__globals__,qualification=f.qualification),\
            patch.dict(f.validate_receipt.__func__.__globals__,qualification=f.qualification),\
            patch.object(b,'reader_callback',f.reader_callback),patch.object(b,'verify_imported_copy') as imported:
            c.accept_worker(f.lease,f.date,f.marker,{})
        self.assertEqual(imported.call_count,int(linked))
        self.assertTrue(f.finished);self.assertTrue(f.released)
        self.assertNotIn('historical_option_chain.jsonl',f.receipt['artifacts'])
        self.assertEqual(len(f.receipt['immutable_references']),1)
        self.assertFalse(f.receipt['second_replay_executed'])
        return f

    def test_normal_production_acceptance(self):self.accept()
    def test_linked_failed_worker_acceptance(self):self.accept(True)

    def reject(self,change,reason):
        f=self.accept();change(f.receipt)
        p=f.root/'accepted'/f.date/'attempt';(p/'acceptance_receipt.json').write_text(json.dumps(f.receipt),encoding='utf-8')
        # Validate the archived staging bundle, whose compressed bytes are intact.
        staging=f.root/'.work'/f.date/'publish_attempt'
        (staging/'acceptance_receipt.json').write_text(json.dumps(f.receipt),encoding='utf-8')
        with patch.dict(f.validate_receipt.__func__.__globals__,qualification=f.qualification):
            with self.assertRaisesRegex((RuntimeError,AssertionError),reason):f.validate_receipt(staging,f.date)

    def test_missing_reference_rejected(self):self.reject(lambda r:r.update(immutable_references=[]),'EXACT_CHAIN_REFERENCE_REQUIRED')
    def test_duplicate_reference_rejected(self):self.reject(lambda r:r['immutable_references'].append(r['immutable_references'][0]),'EXACT_CHAIN_REFERENCE_REQUIRED')
    def test_stored_hash_mismatch_rejected(self):self.reject(lambda r:r['immutable_references'][0].update(stored_sha256='0'*64),'IMMUTABLE_CHAIN_AUTHORITY_MISMATCH')
    def test_decoded_hash_mismatch_rejected(self):self.reject(lambda r:r['immutable_references'][0].update(raw_sha256='0'*64),'IMMUTABLE_CHAIN_RAW_HASH_MISMATCH')
    def test_wrong_authority_rejected(self):self.reject(lambda r:r['immutable_references'][0].update(path=str(ROOT/'AGENTS.md')),'IMMUTABLE_CHAIN_AUTHORITY_MISMATCH')
    def test_qualified_hash_mismatch_rejected(self):
        f=self.accept();expected=f.qualification(f.date);expected['historical_option_chain.jsonl']='0'*64
        with self.assertRaisesRegex(RuntimeError,'RECEIPT_QUALIFIED_PAYLOAD_DIVERGENCE'):
            repair.qualified_receipt_payloads(f.receipt,expected,f.selection)
    def test_shadow_archive_rejected(self):
        f=self.accept();f.receipt['artifacts']['historical_option_chain.jsonl']={'raw_sha256':sha(f.first/'historical_option_chain.jsonl')}
        with self.assertRaisesRegex(RuntimeError,'AMBIGUOUS_CHAIN_REPRESENTATION'):
            repair.qualified_receipt_payloads(f.receipt,f.qualification(f.date),f.selection)
    def test_wrong_codec_rejected(self):self.reject(lambda r:r['immutable_references'][0].update(codec='raw'),'IMMUTABLE_CHAIN_CODEC_MISMATCH')
    def test_raw_reference_for_compressed_input(self):
        f=self.accept();r=f.receipt['immutable_references'][0]
        source=Path(r['path']);r.update(codec='raw',raw_sha256=sha(source),raw_bytes=source.stat().st_size)
        f.selection['binding']['stage06_chain_storage_mode']='zstd'
        expected=f.qualification(f.date);expected.pop('historical_option_chain.jsonl')
        self.assertEqual(repair.qualified_receipt_payloads(f.receipt,expected,f.selection),expected)


if __name__=='__main__':unittest.main(verbosity=2)
