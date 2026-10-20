"""Date/attempt-owned journal namespace; exact-file release remains unchanged."""
import json
from pathlib import Path
from signalforge.runtime.storage_governance_v100 import require, sha, digest, release_verified_scratch
from tools.workflow.historical_replay.production_storage_governed_recovery_lifecycle_v100 import ProductionRecoveryLifecycle


class DateOwnedScratchRecoveryLifecycle(ProductionRecoveryLifecycle):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        permit = self.g.snapshot()['leases'][self.lease]['permit']
        require(permit.get('scratch_release_adapter_sha256') == sha(Path(__file__)), 'SCRATCH_RELEASE_BINDING_CHANGED')

    def cleanup_journal_root(self, aids):
        l = self.g.snapshot()['leases'][self.lease]
        date = l['active_date']
        require(date in l['permit']['dates'] and l['publication'], 'DATE_PUBLICATION_REQUIRED')
        attempt = l['dates'][date]['attempt_id']
        require(aids and len(set(aids)) == len(aids), 'EXACT_FILE_LIST_REQUIRED')
        for aid in aids:
            a = l['artifacts'][aid]
            require(a['date'] == date and a['attempt_id'] == attempt and a['retention_owner'] == l['permit']['run_id'] and a['run_id'] == l['run_id'],
                    'SCRATCH_DATE_ATTEMPT_OWNER_MISMATCH')
        # Receipt and attempt stay stable during interrupted cleanup.
        # A different date cannot import or bypass another date's journal records.
        key = digest({'lease':self.lease, 'date':date, 'attempt':attempt,
                      'receipt':l['publication']['receipt_sha256']})
        return self.g.root / ('cleanup_date_' + key)

    def cleanup(self, aids, *, inject=lambda stage:None):
        l = self.g.snapshot()['leases'][self.lease]; date = l['active_date']
        require(l['publication'] is not None, 'NO_ACCEPTED_PUBLICATION')
        self.validate_receipt(l['publication']['accepted'], date)
        checkpoint = json.loads(self.ledger.read_text(encoding='utf-8'))
        records = release_verified_scratch(self.g, self.lease, aids, checkpoint=checkpoint,
            checkpoint_path=self.ledger,
            receipt_sha256=sha(Path(l['publication']['accepted'])/'acceptance_receipt.json'),
            verify_keeper=self.verify_keeper, journal_root=self.cleanup_journal_root(aids), inject=inject)
        accounting = self.g.reconcile_date(self.lease, date=date, checkpoint=checkpoint,
                                           receipt_sha256=l['publication']['receipt_sha256'])
        return records, accounting
