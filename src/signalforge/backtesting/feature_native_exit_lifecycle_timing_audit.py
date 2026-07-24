"""Artifact adapter for exit-lifecycle timing and quote-cessation audit."""
from __future__ import annotations

import csv, hashlib, json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from signalforge.engines.execution.historical_exit_lifecycle_audit import (
    SCHEMA_VERSION, LifecycleAuditPolicy, classify_lifecycle_row,
)


def sha256(path: Path) -> str:
    h=hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024), b''): h.update(chunk)
    return h.hexdigest()


def read_jsonl(path: Path):
    with path.open('r', encoding='utf-8-sig') as f:
        for line in f:
            if line.strip(): yield json.loads(line)


def write_csv(path: Path, rows: list[dict[str, Any]], fields: tuple[str,...]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='') as f:
        w=csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)


def gap_bucket(value: Any) -> str:
    try: x=int(value)
    except (TypeError, ValueError): return 'missing'
    if x <= 1: return '0_1_days'
    if x <= 3: return '2_3_days'
    if x <= 5: return '4_5_days'
    if x <= 10: return '6_10_days'
    if x <= 20: return '11_20_days'
    if x <= 30: return '21_30_days'
    return '31_plus_days'


def build_exit_lifecycle_timing_audit(*, lifecycle_manifest_path: Path,
                                      observability_summary_path: Path,
                                      output_dir: Path,
                                      bounded_prior_close_days: int = 3) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    policy=LifecycleAuditPolicy(bounded_prior_close_days=bounded_prior_close_days)
    obs=json.loads(observability_summary_path.read_text(encoding='utf-8-sig'))
    rows_path=output_dir/'signalforge_exit_lifecycle_timing_audit_rows.jsonl'
    implementation_path=output_dir/'signalforge_exit_lifecycle_implementation_manifest.jsonl'
    strategy_path=output_dir/'signalforge_exit_lifecycle_timing_by_strategy_horizon.csv'
    category_path=output_dir/'signalforge_exit_lifecycle_timing_category_counts.csv'
    summary_path=output_dir/'signalforge_exit_lifecycle_timing_audit_summary.json'
    counts=Counter(); groups=defaultdict(Counter); gaps=Counter(); input_count=0
    with rows_path.open('w',encoding='utf-8') as out, implementation_path.open('w',encoding='utf-8') as impl:
        for row in read_jsonl(lifecycle_manifest_path):
            input_count += 1
            resolution=classify_lifecycle_row(row, policy=policy)
            category=resolution['lifecycle_audit_category']
            counts[category]+=1
            group=(str(row.get('strategy') or ''), str(row.get('holding_period_days') or ''))
            groups[group][category]+=1
            gaps[gap_bucket(row.get('execution_nearest_before_days'))]+=1
            enriched={**row, **resolution}
            out.write(json.dumps(enriched,sort_keys=True,default=str)+'\n')
            impl.write(json.dumps({
                'structure_id':row.get('structure_id'),'strategy':row.get('strategy'),
                'holding_period_days':row.get('holding_period_days'),
                'lifecycle_audit_category':category,
                'recommended_implementation':resolution['recommended_implementation'],
            },sort_keys=True,default=str)+'\n')
    group_rows=[]
    for (strategy,horizon), c in sorted(groups.items()):
        group_rows.append({'strategy':strategy,'holding_period_days':horizon,'row_count':sum(c.values()),
                           'category_counts':json.dumps(dict(sorted(c.items())),sort_keys=True)})
    write_csv(strategy_path,group_rows,('strategy','holding_period_days','row_count','category_counts'))
    write_csv(category_path,[{'category':k,'row_count':v,'fraction':v/input_count if input_count else 0.0}
                             for k,v in sorted(counts.items())],('category','row_count','fraction'))
    obs_counts=obs.get('observability_category_counts') or {}
    checks={
        'observability_ready': bool(obs.get('is_ready')),
        'observability_blockers_zero': int(obs.get('blocker_count') or 0)==0,
        'invalid_crossed_bid_ask_rows_six': int(obs_counts.get('invalid_or_crossed_bid_ask_quote') or 0)==6,
        'other_partial_zero': int(obs_counts.get('other_partial_outcome') or 0)==0,
        'lifecycle_rows_9154': input_count==9154,
        'all_lifecycle_rows_classified': sum(counts.values())==input_count,
        'canonical_mutation_not_performed': True,
    }
    blockers=[k for k,v in checks.items() if not v]
    summary={
        'adapter_type':'feature_native_exit_lifecycle_timing_audit_builder',
        'artifact_type':'signalforge_exit_lifecycle_timing_audit',
        'contract':'exit_lifecycle_timing_audit','schema_version':SCHEMA_VERSION,
        'is_ready':not blockers,'blocker_count':len(blockers),'blockers':blockers,'checks':checks,
        'input_row_count':input_count,'category_counts':dict(sorted(counts.items())),
        'nearest_prior_gap_bucket_counts':dict(sorted(gaps.items())),
        'policy':policy.contract(),
        'inputs':{'lifecycle_manifest_path':str(lifecycle_manifest_path),'lifecycle_manifest_sha256':sha256(lifecycle_manifest_path),
                  'observability_summary_path':str(observability_summary_path),'observability_summary_sha256':sha256(observability_summary_path)},
        'paths':{'rows_path':str(rows_path),'implementation_manifest_path':str(implementation_path),
                 'strategy_horizon_path':str(strategy_path),'category_counts_path':str(category_path),'summary_path':str(summary_path)},
        'canonical_mutation_policy':'none','promotion_performed':False,'commit_performed':False,
        'recommended_next_action':'implement_calendar_alignment_and_bounded_prior_close_ablation_then_same_and_multi_expiration_lifecycle_models',
    }
    summary_path.write_text(json.dumps(summary,indent=2,sort_keys=True),encoding='utf-8')
    return summary
