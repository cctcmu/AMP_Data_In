import sqlite3
conn = sqlite3.connect(r'C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\app\data\amp.db')
for t in ['records', 'peptides', 'peptide_segments', 'id_index', 'kmer_index', 'meta', 'files']:
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({t})").fetchall()]
    cnt = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    print(f"{t} ({cnt} rows): {cols}")
