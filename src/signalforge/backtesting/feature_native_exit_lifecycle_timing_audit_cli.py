from __future__ import annotations
import argparse,json
from pathlib import Path
from signalforge.backtesting.feature_native_exit_lifecycle_timing_audit import build_exit_lifecycle_timing_audit

def main()->int:
    p=argparse.ArgumentParser(); p.add_argument('--lifecycle-manifest',required=True); p.add_argument('--observability-summary',required=True); p.add_argument('--output-dir',required=True); p.add_argument('--bounded-prior-close-days',type=int,default=3)
    a=p.parse_args(); s=build_exit_lifecycle_timing_audit(lifecycle_manifest_path=Path(a.lifecycle_manifest),observability_summary_path=Path(a.observability_summary),output_dir=Path(a.output_dir),bounded_prior_close_days=a.bounded_prior_close_days)
    print(json.dumps(s,indent=2,sort_keys=True)); return 0 if s.get('is_ready') else 1
if __name__=='__main__': raise SystemExit(main())
