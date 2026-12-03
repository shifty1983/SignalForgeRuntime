import json, sys
from pathlib import Path

src=Path(sys.argv[1]); out=Path(sys.argv[2]); rows=[]
for line in src.read_text(encoding='utf-8').splitlines():
    x=json.loads(line); root,exp,right,strike=x['contract_key'].split('|')
    rows.append({'contract_identifier':f'{root}|{exp}|{right.lower()}|{float(strike):.8f}','multiplier':float(x['multiplier']),'deliverable_semantics':x['deliverable_semantics'],'standard_adjusted_classification':x['standard_adjusted_classification'],'authority_source':x['authority_source'],'source_sha256':x['authority_sha256'],'producer_version':x['producer_version']})
out.parent.mkdir(parents=True,exist_ok=True); out.write_text(''.join(json.dumps(x,sort_keys=True)+'\n' for x in rows),encoding='utf-8')
print(len(rows))
