import sqlite3
from pathlib import Path

db = Path('data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/options_data/thetadata_option_observation_authority_v1571/state/acquisition_state_v1571.sqlite')
c = sqlite3.connect(db)
print(c.execute("select name from sqlite_master where type='table'").fetchall())
for row in c.execute('select stream, min(quote_date), max(quote_date), count(distinct quote_date), count(*) from requests group by stream order by stream'):
    print('stream_summary', row)
for row in c.execute('select status, count(*), count(distinct quote_date), min(quote_date), max(quote_date) from requests group by status order by status'):
    print('status_summary', row)
for t in c.execute("select name from sqlite_master where type='table'").fetchall():
    name=t[0]
    print(name, c.execute(f'pragma table_info({name})').fetchall())
    print('count', c.execute(f'select count(*) from {name}').fetchone()[0])
