# June 27 Exceptional Attempt Integration Candidate v1.0.1

**Decision: BLOCKED_FOR_COMPLETE_EXCEPTION_OWNER_REVIEW.** This package records substantial read-only prefix verification and isolated candidate tests. It does not claim that exceptional controller/storage integration is complete, accepted, qualified, or executable.

## Scope

The work uses the existing one-time June 27 amendment, registry extension, and allocation candidate. The only implementation changes in this step add a read-only verifier for the actual accepted prefix and an isolated atomic reference-import operation. No accepted controller or storage-governance module was changed. No live decision, permit, lease, checkpoint, receipt, or workflow record was written.

## Verified accepted prefix

`artifacts/current_run/sustain103_june27_exceptional_attempt_integration_candidate_v100/accepted_prefix_physical_proof_v100.json` records 443 accepted dates, 2021-09-08 through 2023-06-26. Its SHA-256 is `0e9602fcdf4f0365b348465f7f402c1dda605f81f151aca93af9e1f158c0a04a`; the canonical prefix digest is `acdb0b4fc361bfd48bc90b60dbb41493f6a61952479727cb5950fe56667524a0`.

The read-only verifier reconciled 440 parent dates and three additional batch-0056 dates against 56 batch manifests, 443 physical acceptance receipts, corresponding lease accounting, checkpoint ledgers, and closed-lease archive digests. All 443 receipt digests and all date/receipt/bundle/accounting/checkpoint bindings matched. Every receipt reported the same core, manifest, qualification-package, and storage-policy identities. The 73 original source pins match across the parent and batch manifests. No sealed Stage 02-13 archive payload was rehashed or copied. June 27 was not included in the prefix.

A focused fixture test also exercised append-safe import of the 443 references into a disposable `.isolated` lineage, including interruption after pending-file fsync, exact replay, and idempotent reuse. The resulting fixture manifest explicitly remains `REFERENCE_ONLY_NOT_ACCEPTED`; it is not a new lease checkpoint, accounting entry, publication, or controller acceptance.

## Live-state reconciliation

The original continuation remains `FAILED_BLOCKED`; batch `sustain103_0056`, lease `2b50fecb297b4d40bceb468eda1d5284`, and attempt `b6d0a70da88a4888903ee5d6734b9158` remain failed. June 27 remains `UNKNOWN_PHASE`, attempt count 1, `max_attempts=1`, `retry_dates=[]`. The registered controller and worker process identities are no longer live. June 27 has no attempt directory, worker result, publication intent, accounting entry, checkpoint entry, or registered scratch artifact. June 26 remains `COMPLETE_ACCEPTED` at checkpoint generation 3 with receipt SHA-256 `ec5e2b2216b300bbde3203c652eba2e7b3d90cfc2547251134fcbd3f346e657a`. The original permit expired at 2026-10-22T03:31:16Z.

The original plan remains SHA-256 `b9fa690dd72539da399a43a9a1d87bbee1af54ceb0040cc575e1d70fdb6b309c`. One physical source-pin divergence remains: `tests/test_production_recovery_execution_v100.py` is pinned by the original plan at `181263ff75e724ee2e33d8d33b08154c6c8952272a50798e8431b6b775dfb595`, while its physical hash is `2d3a94d0951be843b6be6f73e55699e2c3532dd98e44fb332ff2cdc608c9cb54`. The separate Gate 536 successor-source owner decision binds the current source through candidate ZIP SHA-256 `203a60bc84da4de8efbf4ae5531b34f52154034b788a746ca9739c0f44572b85`; the original pin was not changed, and historical byte/behavioral equivalence is not claimed. Any new-lineage source set must bind this accepted successor transition explicitly.

Protected evidence hashes at reconciliation: parent manifest `3744f416045106f9ba3b266bf5a03f97beda830c262e59dfc000354f5d598a1c`; batch manifest `30f9640198d80028c5a9c2e94d6a970bb477b049ceb9fc8d25be175011f923ac`; admission state `b2413ff10c2d6d856da839bf91092db6980eb5ba99b1c1f3e53c13ac527740fc`; checkpoint `906a6d2c10118fa5a28567c70a70239e2d3060eedfea24a67b702814473fdbbc`; June 27 stop record `d0af399b69543920cfb212158ba7a9b72be7a725c6af056d2cef8de078ee1adb`.

## Focused validation

Command:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_sustain103_june27_exceptional_attempt_candidate_v100.py
```

Result: **14/14 passed**. The added tests verify the physical 443-date prefix and interruption-safe, idempotent reference import. Existing candidate tests continue to cover the fixture-only exception allocation, authorization rejection, evidence corruption, and permit/capacity guards.

Updated candidate implementation SHA-256: `ee2ebb876a7b36dd0c9ce1413ef575415dd74c59303f084d3ce67a25139c99de`.

Updated focused test SHA-256: `3226cd39f2f488caac9155443b9889f43e2abc7493b4f80541f2c3af9fbbcd9f`.

The detailed report is `artifacts/current_run/sustain103_june27_exceptional_attempt_integration_candidate_v100/implementation_report_v101.json`, SHA-256 `1bc5674ce6bacc9465413c424f7fd6cfb69519e8b307f5ff9aebb99fe66b8429`.

## Remaining blocking integration work

1. The amendment remains a draft. Development authorization is not policy acceptance.
2. The accepted administrative registry is still sequence 18 and does not accept `EXCEPTIONAL_ATTEMPT_AUTHORIZATION`; the extension is a fixture candidate only.
3. The original `BatchController.execute()` rejects `FAILED_BLOCKED` leases with `FAILED_EVIDENCE_REQUIRES_SEPARATE_DISPOSITION`. The candidate does not allocate a new lease through an accepted exception-aware API.
4. The original controller has no accepted-prefix reference-import contract. The tested reference manifest is deliberately not presented as a lease checkpoint or accounting entry.
5. No successor execution path has been run through the actual v103 controller, actual worker subprocess, publication, accounting, checkpoint acceptance, or batch-0057 admission. The prior actual-worker rehearsal tested registration/phase boundaries only; it is not a successful end-to-end recovery rehearsal.
6. The original permit is expired. A separately authorized new permit for the new lineage would be required after policy and source qualification.

Therefore the candidate is **not ready for exceptional owner authorization, permit issuance, or live execution**. The next implementation gate must build and test the isolated successor controller/storage seam that consumes the verified prefix references while preserving ordinary per-date accounting, and run the original Windows controller/worker subprocess path with deterministic fixture production through publication and a separate batch-0057 lease/permit. Only after that implementation is reviewed can the owner decide whether to accept the amendment and exact source hashes.
