SignalForge v1.4.8 interrupted v1363 closure recovery v1.0.367

The canonical v1268 producer is already complete at 1,313 dates, but the v1363 wrapper closing JSON was not written because the wrapper was interrupted.

v1367 is read-only. It does not replay Forecast dates and does not mutate workflow/current.

It reconstructs completion evidence from:
- v1268 canonical completion summary
- v1358 corrected authority
- original v1256 authority referenced by v1358
- canonical date-bearing partition scan
- any surviving v1363 preservation evidence

It deliberately reports old-partition preservation separately. If that evidence did not survive the interruption, the next gate is a narrow producer write-set proof, not a replay.
