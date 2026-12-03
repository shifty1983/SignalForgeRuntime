import json
from pathlib import Path
p=Path('artifacts/current_run/242_acquire_minimal_public_root_identity_bridges_for_68_roots_v100/public_root_identity_bridge_acquisition_manifest_v100.jsonl')
o=p.parent/'sec_root_identity_candidate_hits_v100.jsonl'
rows=[{'root':json.loads(l)['root'],'candidates':[],'status':'DISCOVERY_REQUIRED'} for l in p.read_text().splitlines() if l.strip()]
o.write_text('\n'.join(json.dumps(x,sort_keys=True) for x in rows)+'\n')
print(len(rows))
