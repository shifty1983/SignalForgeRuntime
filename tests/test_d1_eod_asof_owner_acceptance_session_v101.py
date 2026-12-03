from __future__ import annotations
import json, shutil, tempfile, unittest, uuid
from pathlib import Path
from tools.workflow.owner_authorization import d1_eod_asof_owner_acceptance_session_v101 as session

class AsOfOwnerSessionFixtureTests(unittest.TestCase):
    def setUp(self):
        self.base=session.ROOT/session.PACKAGE/"fixtures"
        self.base.mkdir(parents=True,exist_ok=True)
        self.root=self.base/("fixture_"+uuid.uuid4().hex)
        self.root.mkdir()
        (self.root/"d1_eod_owner_fixture_marker_v101.json").write_text(json.dumps({"fixture_only":True,"path":self.root.name}),encoding="utf-8")
    def tearDown(self):
        if self.root.exists(): shutil.rmtree(self.root)
    @staticmethod
    def inputs(*values):
        it=iter(values)
        return lambda _prompt: next(it)
    def approve_reject_inputs(self):
        return self.inputs("ISOLATED TEST OWNER","APPROVE POLICY_ACCEPTANCE","fixture policy rationale","ISOLATED TEST OWNER","REJECT SOURCE_QUALIFICATION","fixture source rejection rationale")
    def test_separate_decisions_verify_independently_in_fixture(self):
        outcome=session.run_session(fixture_root=self.root,input_fn=self.approve_reject_inputs())
        verified=session.verify_decisions(decision_root=self.root,fixture=True)
        self.assertTrue(outcome["fixture_only"])
        self.assertEqual(verified["policy"]["decision"],"APPROVE")
        self.assertEqual(verified["source"]["decision"],"REJECT")
    def test_altered_manifest_hash_fails_closed(self):
        with self.assertRaisesRegex(session.AcceptanceBlocked,"MANIFEST_HASH_MISMATCH"):
            session.verify_evidence(expected_manifest_sha256="0"*64)
    def test_wrong_identity_incomplete_choice_and_rationale_rejected(self):
        with self.assertRaisesRegex(session.AcceptanceBlocked,"IDENTITY_ATTESTATION"):
            session.run_session(fixture_root=self.root,input_fn=self.inputs("WRONG OWNER"))
        with self.assertRaisesRegex(session.AcceptanceBlocked,"EXPLICIT_DECISION_REQUIRED"):
            session.run_session(fixture_root=self.root,input_fn=self.inputs("ISOLATED TEST OWNER","yes"))
        with self.assertRaisesRegex(session.AcceptanceBlocked,"RATIONALE_REQUIRED"):
            session.run_session(fixture_root=self.root,input_fn=self.inputs("ISOLATED TEST OWNER","APPROVE POLICY_ACCEPTANCE",""))
    def test_duplicate_publication_preserves_immutable_records(self):
        session.run_session(fixture_root=self.root,input_fn=self.approve_reject_inputs())
        before={p.name:session.sha(p) for p in self.root.glob("*.json") if not p.name.endswith("marker_v101.json")}
        session.run_session(fixture_root=self.root,input_fn=lambda _p:self.fail("must not prompt for immutable decisions"))
        after={p.name:session.sha(p) for p in self.root.glob("*.json") if not p.name.endswith("marker_v101.json")}
        self.assertEqual(before,after)
    def test_complete_interrupted_write_recovers_and_incomplete_pending_blocks(self):
        verified=session.verify_evidence()
        record=session.build_record("policy","APPROVE","ISOLATED TEST OWNER","fixture interrupted policy",verified,fixture=True)
        pending=self.root/session.POLICY_FILE
        pending=pending.with_name(pending.name+".pending")
        pending.write_bytes((json.dumps(record,sort_keys=True,indent=2,ensure_ascii=True)+"\n").encode("ascii"))
        result=session.run_session(fixture_root=self.root,input_fn=self.inputs("ISOLATED TEST OWNER","REJECT SOURCE_QUALIFICATION","fixture source rationale"))
        self.assertEqual(result["decisions"][0]["status"],"INTERRUPTED_DECISION_RECOVERED")
        broken=self.base/("fixture_"+uuid.uuid4().hex); broken.mkdir()
        (broken/"d1_eod_owner_fixture_marker_v101.json").write_text(json.dumps({"fixture_only":True,"path":broken.name}),encoding="utf-8")
        (broken/(session.POLICY_FILE+".pending")).write_text("{}",encoding="ascii")
        with self.assertRaises(session.AcceptanceBlocked):
            session.run_session(fixture_root=broken,input_fn=lambda _p:self.fail("corrupt pending must fail before prompt"))
        shutil.rmtree(broken)

if __name__=="__main__": unittest.main()
