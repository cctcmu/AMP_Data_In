import sqlite3

AMP_DB = r'C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\app\data\amp.db'
FTS_DB = r'C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\app\data\fts.db'

fts_conn = sqlite3.connect(FTS_DB)
fts_conn.execute('ATTACH DATABASE ? AS amp', (AMP_DB,))
fts_conn.execute('DELETE FROM records_fts')
sql = """
    INSERT INTO records_fts (seq_key, name, notes, reference, target_raw,
        target_desc, organism_norm, target_class, chem_mod,
        peptide_class, dataset, url, owner_peptide_id, series_id, data_id)
    SELECT seq_key, name, notes, reference, target_raw,
        target_desc, organism_norm, target_class, chem_mod,
        peptide_class, dataset, url, owner_peptide_id, series_id, data_id
    FROM amp.records
    WHERE seq_key IS NOT NULL AND seq_key != ''
"""
fts_conn.execute(sql)
fts_conn.commit()
count = fts_conn.execute('SELECT COUNT(*) FROM records_fts').fetchone()[0]
print(f'FTS rebuilt: {count} rows')
fts_conn.close()
