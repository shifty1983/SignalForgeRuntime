"""Additive Stage05 exact-pair binding; accepted527 lifecycle remains untouched."""
from contextlib import contextmanager
from pathlib import Path
import threading

from signalforge.runtime.storage_governance_v100 import require, sha, _INTERNAL_IO
from signalforge.runtime.storage_atomic_promotion_v100 import AtomicScratchPromotion
from tools.workflow.historical_replay.storage_governed_recovery_lifecycle_v100 import (
    GovernedRecoveryLifecycle, ROOT,
)

PRODUCER_PATH=ROOT/'src/signalforge/runtime/historical_replay/single_date_opportunity_adapter_v100.py'
PRODUCER_SHA='e79e199868f03cbd299a44d56778e31618e9a1fb6939e703df62aab59bf89e87'
BASE_PATH=ROOT/'tools/workflow/historical_replay/storage_governed_recovery_lifecycle_v100.py'
BASE_SHA='18a0b3b8c6b89fed0b0af7043f700abd7e84a4ed85cd37441cb646f18f18ba70'


class Stage05AtomicReplacementLifecycle(GovernedRecoveryLifecycle):
    def __init__(self,*args,**kwargs):
        require(sha(BASE_PATH)==BASE_SHA and sha(PRODUCER_PATH)==PRODUCER_SHA,'STAGE05_COMPATIBILITY_PREDECESSOR_CHANGED')
        super().__init__(*args,**kwargs)
        self.atomic_promotion=AtomicScratchPromotion(self.g,self.lease)

    def stage05_authorization(self, target):
        l=self.g.snapshot()['leases'][self.lease];date=l['active_date']
        require(l['status']=='RUNNING' and self.selection and self.selection['decision_date']==date,'STAGE05_FROZEN_SELECTION_REQUIRED')
        if not self.fixture:
            require(self.frozen_selection(date,l['permit'])==self.selection,'STAGE05_SELECTION_CHANGED')
        attempt=l['dates'][date]['attempt_id']
        allowed={self.root/'.work'/date/attempt/f'replay_{n}'/date/'opportunity.jsonl' for n in (1,2)}
        target=Path(target).absolute()
        require(target in allowed,'STAGE05_TARGET_NOT_IN_EXACT_REPLAY_BOUNDARY')
        require(sha(PRODUCER_PATH)==PRODUCER_SHA,'STAGE05_PRODUCER_CHANGED')
        expected=self.selection['metadata']['05_OPPORTUNITY.COMPLETE.json']['output']['sha256']
        authorization={'producer_path':str(PRODUCER_PATH),'producer_sha256':PRODUCER_SHA,'decision_date':date,
            'target':str(target),'purpose':'STAGE05_EXACT_TEMPORARY_PROMOTION'}
        return expected,authorization

    def promote_stage05(self, source, target, *, inject=lambda stage:None):
        expected,authorization=self.stage05_authorization(target)
        return self.atomic_promotion.promote(source,target,expected_sha256=expected,authorization=authorization,inject=inject)

    @contextmanager
    def io_scope(self):
        # Original guard remains active; direct os.rename/replace and Path.rename
        # are still rejected. Only Path.replace of this exact bound pair is routed.
        owner=threading.get_ident();original_replace=Path.replace
        with super().io_scope():
            def replace(path,target):
                if _INTERNAL_IO.get():return original_replace(path,target)
                require(threading.get_ident()==owner,'STAGE05_UNKNOWN_REPLACEMENT_THREAD')
                self.promote_stage05(path,target)
                return Path(target)
            Path.replace=replace
            try:yield
            finally:Path.replace=original_replace
