from __future__ import annotations
import argparse, json
from pathlib import Path
from signalforge.backtesting.feature_native_package_common_date_rebuild import build_package_common_date_rebuild

def main() -> int:
    parser=argparse.ArgumentParser()
    parser.add_argument("--repo-root",required=True,type=Path)
    parser.add_argument("--output-dir",required=True,type=Path)
    args=parser.parse_args()
    summary=build_package_common_date_rebuild(repo_root=args.repo_root,output_dir=args.output_dir)
    print(json.dumps(summary,indent=2,sort_keys=True,default=str))
    return 0 if summary.get("is_ready") else 1
if __name__=="__main__": raise SystemExit(main())
