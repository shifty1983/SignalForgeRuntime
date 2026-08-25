from __future__ import annotations
from dataclasses import dataclass
from datetime import date, datetime
import json, math, statistics
from pathlib import Path
from typing import Mapping, Sequence
from .contracts_v1528 import CandidateExpectancyAttachment, ExpectancyCohortKey, ExpectancyEvidence

ENGINE_ID="signalforge_hierarchical_expectancy_aggregation_v1531"
ENGINE_VERSION="1.5.31"
KAPPA_GRID=(0.25,0.5,1.0,2.0,4.0,8.0,16.0,32.0,64.0,128.0,256.0)

@dataclass
class _Stats:
    all_rows:int=0
    labeled:int=0
    positive:int=0
    pnl_values:list[float]|None=None
    debit_return_values:list[float]|None=None
    def __post_init__(self):
        if self.pnl_values is None:self.pnl_values=[]
        if self.debit_return_values is None:self.debit_return_values=[]
    @property
    def negative_or_zero(self): return self.labeled-self.positive
    @property
    def mean_pnl(self): return statistics.mean(self.pnl_values) if self.pnl_values else None
    @property
    def median_pnl(self): return statistics.median(self.pnl_values) if self.pnl_values else None
    @property
    def mean_return_on_debit(self): return statistics.mean(self.debit_return_values) if self.debit_return_values else None

def _percentile(values:Sequence[float],q:float):
    if not values:return None
    ordered=sorted(values)
    if len(ordered)==1:return ordered[0]
    pos=q*(len(ordered)-1); lo=int(math.floor(pos)); hi=int(math.ceil(pos))
    if lo==hi:return ordered[lo]
    frac=pos-lo
    return ordered[lo]*(1-frac)+ordered[hi]*frac

def _beta_binomial_log_marginal(pos:int,n:int,parent_p:float,kappa:float):
    if n<=0:return 0.0
    mu=min(max(parent_p,1e-6),1-1e-6)
    a=mu*kappa; b=(1-mu)*kappa; neg=n-pos
    return (math.lgamma(n+1)-math.lgamma(pos+1)-math.lgamma(neg+1)
            +math.lgamma(pos+a)+math.lgamma(neg+b)-math.lgamma(n+a+b)
            -math.lgamma(a)-math.lgamma(b)+math.lgamma(a+b))

def _estimate_kappa(rows):
    usable=[r for r in rows if r[1]>0 and r[2] is not None]
    if not usable:return 32.0
    best,bscore=KAPPA_GRID[0],float("-inf")
    for k in KAPPA_GRID:
        score=sum(_beta_binomial_log_marginal(pos,n,p,k) for pos,n,p in usable)
        if score>bscore: best,bscore=k,score
    return best

def _posterior(stats,parent_p,kappa):
    if stats is None or stats.labeled==0:return parent_p,0.0
    n=stats.labeled
    return (stats.positive+kappa*parent_p)/(n+kappa), n/(n+kappa)

def _blend(child,child_n,parent,kappa):
    if child is None or child_n<=0:return parent,0.0
    if parent is None:return child,1.0
    w=child_n/(child_n+kappa)
    return w*child+(1-w)*parent,w

def _key_from_string(s:str):
    family,hpart,rest=s.split("|",2); h=int(hpart.split("=",1)[1])
    if "|c=" in rest:gpart,cpart=rest.rsplit("|c=",1)
    else:gpart,cpart=rest,"none"
    g=gpart[2:] if gpart.startswith("g=") else gpart
    return ExpectancyCohortKey(family_id=family,horizon_days=h,geometry_signature=g,
                               conditioning_signature=None if cpart=="none" else cpart)

class HierarchicalExpectancyStore:
    def __init__(self,*,history_cutoff,family_stats,coarse_stats,fine_stats,
                 coarse_parent,fine_parent,excluded_labeled_after_cutoff,
                 included_labeled_rows,included_unlabeled_rows):
        self.history_cutoff=history_cutoff
        self.family_stats=dict(family_stats); self.coarse_stats=dict(coarse_stats); self.fine_stats=dict(fine_stats)
        self.coarse_parent=dict(coarse_parent); self.fine_parent=dict(fine_parent)
        self.excluded_labeled_after_cutoff=excluded_labeled_after_cutoff
        self.included_labeled_rows=included_labeled_rows; self.included_unlabeled_rows=included_unlabeled_rows
        coarse_rows=[]
        for ck,s in self.coarse_stats.items():
            parent=self.family_stats.get(self.coarse_parent[ck])
            if parent and parent.labeled:
                pp=(parent.positive+.5)/(parent.labeled+1.0)
                coarse_rows.append((s.positive,s.labeled,pp))
        self.coarse_kappa=_estimate_kappa(coarse_rows)
        fine_rows=[]
        for fk,s in self.fine_stats.items():
            ck=self.fine_parent[fk]; famk=self.coarse_parent.get(ck); fam=self.family_stats.get(famk) if famk else None
            if fam and fam.labeled:
                fp=(fam.positive+.5)/(fam.labeled+1.0)
                cp,_=_posterior(self.coarse_stats.get(ck),fp,self.coarse_kappa)
                fine_rows.append((s.positive,s.labeled,cp))
        self.fine_kappa=_estimate_kappa(fine_rows)

    @classmethod
    def from_outcome_jsonl(cls,path,*,history_cutoff):
        fam={}; coarse={}; fine={}; cp={}; fp={}
        excl=inc_lab=inc_unlab=0; cutoff=history_cutoff.date()
        def stat(m,k):
            if k not in m:m[k]=_Stats()
            return m[k]
        with Path(path).open("r",encoding="utf-8",errors="ignore") as fh:
            for line in fh:
                row=json.loads(line); c=row["cohorts"]
                fk,ck,finek=c["family_horizon"],c["coarse_geometry"],c["fine_geometry"]
                labeled=row.get("realized_pnl") is not None
                if labeled:
                    rex=row.get("realized_exit_date")
                    if rex is None:continue
                    if date.fromisoformat(str(rex)[:10])>=cutoff:
                        excl+=1; continue
                    inc_lab+=1
                else:inc_unlab+=1
                cp.setdefault(ck,fk); fp.setdefault(finek,ck)
                if cp[ck]!=fk or fp[finek]!=ck:raise ValueError("cohort parent collision")
                for s in (stat(fam,fk),stat(coarse,ck),stat(fine,finek)):
                    s.all_rows+=1
                    if labeled:
                        s.labeled+=1; s.positive+=int(row.get("positive_outcome") is True)
                        s.pnl_values.append(float(row["realized_pnl"]))
                        if row.get("return_on_debit") is not None:s.debit_return_values.append(float(row["return_on_debit"]))
        return cls(history_cutoff=history_cutoff,family_stats=fam,coarse_stats=coarse,fine_stats=fine,
                   coarse_parent=cp,fine_parent=fp,excluded_labeled_after_cutoff=excl,
                   included_labeled_rows=inc_lab,included_unlabeled_rows=inc_unlab)

    def attach(self,*,candidate_id,as_of,family_key,coarse_key,fine_key):
        if as_of!=self.history_cutoff:raise ValueError("attachment as_of must equal store history_cutoff")
        family=self.family_stats.get(family_key)
        if family is None or family.labeled==0:raise KeyError(f"No family+horizon evidence for {family_key}")
        fp=(family.positive+.5)/(family.labeled+1.0)
        fm=family.mean_pnl; fd=family.mean_return_on_debit
        coarse=self.coarse_stats.get(coarse_key)
        cp,cw=_posterior(coarse,fp,self.coarse_kappa)
        cm,cmw=_blend(coarse.mean_pnl if coarse else None,coarse.labeled if coarse else 0,fm,self.coarse_kappa)
        cd,cdw=_blend(coarse.mean_return_on_debit if coarse else None,len(coarse.debit_return_values) if coarse else 0,fd,self.coarse_kappa)
        fine=self.fine_stats.get(fine_key)
        pp,fw=_posterior(fine,cp,self.fine_kappa)
        pm,pmw=_blend(fine.mean_pnl if fine else None,fine.labeled if fine else 0,cm,self.fine_kappa)
        pd,pdw=_blend(fine.mean_return_on_debit if fine else None,len(fine.debit_return_values) if fine else 0,cd,self.fine_kappa)
        levels=(("family_horizon",family_key,family,fp,1.0),
                ("coarse_geometry",coarse_key,coarse,cp,cw),
                ("fine_geometry",fine_key,fine,pp,fw))
        evidence=[]
        for lname,key,s,p,w in levels:
            s=s or _Stats()
            evidence.append(ExpectancyEvidence(
                candidate_id=candidate_id,as_of=as_of,history_cutoff=self.history_cutoff,cohort=_key_from_string(key),
                sample_size=s.labeled,labeled_fraction=(s.labeled/s.all_rows if s.all_rows else None),
                probability_positive=p,mean_pnl=s.mean_pnl,median_pnl=s.median_pnl,
                mean_return_on_debit=s.mean_return_on_debit,mean_return_on_defined_risk=None,
                downside_quantile=_percentile(s.pnl_values,.10),upside_quantile=_percentile(s.pnl_values,.90),
                standard_error=(statistics.stdev(s.pnl_values)/math.sqrt(len(s.pnl_values)) if len(s.pnl_values)>=2 else None),
                confidence=w,features={"hierarchy_level":lname,"all_history_rows":s.all_rows,
                "labeled_history_rows":s.labeled,"negative_or_zero_labeled":s.negative_or_zero,"local_data_weight":w},
                provenance={"engine_id":ENGINE_ID,"engine_version":ENGINE_VERSION,"eligibility_gate_used":False,
                "positive_negative_expectancy_gate_used":False,"history_cutoff_strict":True}))
        return CandidateExpectancyAttachment(
            candidate_id=candidate_id,evidence=tuple(evidence),
            ranking_features={"hierarchical_probability_positive":pp,"hierarchical_mean_pnl":pm,
            "hierarchical_mean_return_on_debit":pd,"family_labeled_support":family.labeled,
            "coarse_labeled_support":coarse.labeled if coarse else 0,"fine_labeled_support":fine.labeled if fine else 0,
            "coarse_local_probability_weight":cw,"fine_local_probability_weight":fw,
            "coarse_local_pnl_weight":cmw,"fine_local_pnl_weight":pmw,
            "coarse_local_debit_return_weight":cdw,"fine_local_debit_return_weight":pdw,
            "coarse_kappa":self.coarse_kappa,"fine_kappa":self.fine_kappa},
            provenance={"engine_id":ENGINE_ID,"engine_version":ENGINE_VERSION,"eligibility_gate_used":False,
            "candidate_removed_for_negative_expectancy":False,"candidate_removed_for_sparse_history":False})
