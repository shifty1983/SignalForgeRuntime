from __future__ import annotations
import math, re
from dataclasses import dataclass, asdict
from typing import Any, Iterable

MODEL_ID = "signalforge_defined_risk_capital_authority_v100"
MODEL_VERSION = "1.0.0"
OCC_RE = re.compile(r"^(?P<root>[A-Z0-9.\-]{1,10})(?P<date>\d{6})(?P<right>[CP])(?P<strike>\d{8})$")
LONG = {"LONG","BUY","B","BTO","BUY_TO_OPEN","BUYTOOPEN"}
SHORT = {"SHORT","SELL","S","STO","SELL_TO_OPEN","SELLTOOPEN"}

@dataclass(frozen=True)
class Leg:
    contract_identifier: str
    side: str
    option_right: str
    strike: float
    quantity: float
    bid: float
    ask: float
    multiplier: float|None
    multiplier_source: str|None

def _f(v:Any,name:str)->float:
    if v is None or isinstance(v,bool): raise ValueError(f"{name}_missing")
    x=float(v)
    if not math.isfinite(x): raise ValueError(f"{name}_nonfinite")
    return x

def parse_occ(v:Any):
    m=OCC_RE.match(str(v or '').strip().upper())
    if not m: return None
    return {"option_right":"CALL" if m.group('right')=='C' else 'PUT',"strike":int(m.group('strike'))/1000.0}

def side(v:Any)->str:
    t=str(v or '').strip().upper().replace('-','_').replace(' ','_')
    if t in LONG: return 'LONG'
    if t in SHORT: return 'SHORT'
    raise ValueError(f"unsupported_side:{v}")

def right(v:Any)->str:
    t=str(v or '').strip().upper()
    if t in {'CALL','C'}: return 'CALL'
    if t in {'PUT','P'}: return 'PUT'
    raise ValueError(f"unsupported_right:{v}")

def normalize_leg(*,contract_identifier,side_value,right_value,strike_value,quantity,bid,ask,multiplier=None,multiplier_source=None)->Leg:
    cid=str(contract_identifier or '').strip()
    if not cid: raise ValueError('contract_identifier_required')
    occ=parse_occ(cid)
    if (right_value is None or str(right_value).strip()=='') and occ: right_value=occ['option_right']
    if (strike_value is None or str(strike_value).strip()=='') and occ: strike_value=occ['strike']
    q=_f(quantity,'quantity'); b=_f(bid,'bid'); a=_f(ask,'ask'); k=_f(strike_value,'strike')
    if q<=0: raise ValueError('quantity_must_be_positive')
    if a<b: raise ValueError('crossed_quote')
    mult=None
    if multiplier not in (None,''):
        mult=_f(multiplier,'multiplier')
        if mult<=0: raise ValueError('multiplier_must_be_positive')
    return Leg(cid,side(side_value),right(right_value),k,q,b,a,mult,multiplier_source)

def signed_qty(leg:Leg)->float: return leg.quantity if leg.side=='LONG' else -leg.quantity

def entry_cashflow(legs:list[Leg])->float:
    return sum((-x.quantity*x.ask) if x.side=='LONG' else (x.quantity*x.bid) for x in legs)

def intrinsic(legs:list[Leg],s:float)->float:
    total=0.0; s=max(0.0,s)
    for x in legs:
        iv=max(s-x.strike,0.0) if x.option_right=='CALL' else max(x.strike-s,0.0)
        total += signed_qty(x)*iv
    return total

def derive(legs:Iterable[Leg])->dict:
    xs=list(legs)
    if not xs: raise ValueError('legs_required')
    cash=entry_cashflow(xs)
    slope=sum(signed_qty(x) for x in xs if x.option_right=='CALL')
    pts=sorted({0.0,*[x.strike for x in xs]})
    mults=[x.multiplier for x in xs]
    mult_complete=all(x is not None for x in mults)
    mult=None
    if mult_complete:
        mult=mults[0]
        if any(abs(x-mult)>1e-12 for x in mults[1:]): raise ValueError('mixed_contract_multipliers')
    if slope < -1e-12:
        return {"bounded_loss":False,"unbounded_loss":True,"marketable_entry_cashflow_premium_units":cash,"exact_min_expiry_pnl_premium_units":None,"exact_max_loss_premium_units":None,"contract_multiplier":mult,"contract_multiplier_authority_complete":mult_complete,"exact_max_loss_dollars":None,"terminal_call_slope":slope,"evaluated_underlying_points":pts,"leg_count":len(xs)}
    vals=[cash+intrinsic(xs,s) for s in pts]
    mn=min(vals); ml=max(0.0,-mn)
    return {"bounded_loss":True,"unbounded_loss":False,"marketable_entry_cashflow_premium_units":cash,"exact_min_expiry_pnl_premium_units":mn,"exact_max_loss_premium_units":ml,"contract_multiplier":mult,"contract_multiplier_authority_complete":mult_complete,"exact_max_loss_dollars":ml*mult if mult_complete else None,"terminal_call_slope":slope,"evaluated_underlying_points":pts,"leg_count":len(xs)}
