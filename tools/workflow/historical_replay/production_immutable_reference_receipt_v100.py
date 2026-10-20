"""Repair only the qualified-payload lookup; accepted lifecycle files stay pinned."""
import ast
import inspect
from pathlib import Path
import textwrap
from signalforge.runtime.storage_governance_v100 import require,safe_path,sha
from tools.workflow.historical_replay.production_configuration_qualification_v100 import ConfigurationQualifiedRecoveryLifecycle as Qualified
from tools.workflow.historical_replay import storage_governed_recovery_lifecycle_v100 as base


def qualified_receipt_payloads(receipt,expected,selection):
    artifacts=receipt['artifacts'];references=receipt.get('immutable_references',[])
    authority=safe_path(base.ROOT/selection['historical_manifest_record']['stage02_path'],base.ROOT)
    require(len(references)==1, 'EXACT_CHAIN_REFERENCE_REQUIRED')
    ref=references[0]
    require(Path(ref['authority_root']).absolute()==base.ROOT and
        safe_path(Path(ref['path']),base.ROOT)==authority and sha(authority)==ref['stored_sha256'],
        'IMMUTABLE_CHAIN_AUTHORITY_MISMATCH')
    mode=selection['binding']['stage06_chain_storage_mode']
    require(ref['codec']==('zstd' if mode=='raw_JSONL' else 'raw') and mode in ('raw_JSONL','zstd'),
        'IMMUTABLE_CHAIN_CODEC_MISMATCH')
    if ref['codec']=='zstd':
        store=base.load_bound(base.STORE,base.STORE_SHA,'_reference_receipt_hash_v100')
        observed,count=store.decoded_digest(authority,ref['raw_bytes'])
    else:observed,count=sha(authority),authority.stat().st_size
    require(observed==ref['raw_sha256'] and count==ref['raw_bytes'], 'IMMUTABLE_CHAIN_RAW_HASH_MISMATCH')
    result={}
    for name in expected:
        if name=='historical_option_chain.jsonl':
            require(name not in artifacts and mode=='raw_JSONL', 'AMBIGUOUS_CHAIN_REPRESENTATION')
            result[name]=ref['raw_sha256']
        else:
            require(name in artifacts, 'MISSING_QUALIFIED_ARCHIVE')
            result[name]=artifacts[name]['raw_sha256']
    require(result==expected, 'RECEIPT_QUALIFIED_PAYLOAD_DIVERGENCE')
    return result


def corrected_validator():
    # All accepted checks remain executable. Replace exactly the defective
    # comprehension, without copying or changing publication/receipt machinery.
    original=Qualified.validate_receipt
    tree=ast.parse(textwrap.dedent(inspect.getsource(original)))
    target=ast.parse("{k:receipt['artifacts'][k]['raw_sha256'] for k in expected}",mode='eval').body
    class Lookup(ast.NodeTransformer):
        count=0
        def visit_DictComp(self,node):
            if ast.dump(node)==ast.dump(target):
                self.count+=1
                return ast.copy_location(ast.parse('qualified_receipt_payloads(receipt, expected, self.selection)',mode='eval').body,node)
            return self.generic_visit(node)
    repair=Lookup();tree=repair.visit(tree)
    require(repair.count==1, 'ACCEPTED_RECEIPT_LOOKUP_CHANGED')
    namespace=dict(original.__globals__);namespace['qualified_receipt_payloads']=qualified_receipt_payloads
    exec(compile(ast.fix_missing_locations(tree),str(Path(__file__)),'exec'),namespace)
    return namespace['validate_receipt']


class ImmutableReferenceQualifiedLifecycle(Qualified):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        if not self.fixture:
            require(self.g.snapshot()['leases'][self.lease]['permit'].get('immutable_receipt_adapter_sha256')==sha(Path(__file__)),
                'IMMUTABLE_RECEIPT_ADAPTER_NOT_BOUND')
    validate_receipt=corrected_validator()
