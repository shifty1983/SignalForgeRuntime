import sqlite3
from pathlib import Path

db = sqlite3.connect('artifacts/expectancy_quote_history_index_v1534/signalforge_option_history_index_v1534.sqlite')
src = Path('data/canonical/signalforge_pipeline/00_qc_source_root/source_raw/options_data/signalforge_option_contract_execution_features_v21.jsonl')
out = Path('artifacts/current_run/95_current_date_surface_input_materialization_v100/parity_source_AAXJ_2026-07-15.jsonl')
rows = db.execute("SELECT source_offset FROM quotes WHERE quote_date=? AND symbol=?", ('2026-07-15', 'AAXJ')).fetchall()
with src.open('rb') as fh, out.open('w', encoding='utf-8') as wh:
    for (offset,) in rows:
        fh.seek(int(offset))
        wh.write(fh.readline().decode('utf-8'))
print(len(rows))
