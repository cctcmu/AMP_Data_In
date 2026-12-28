import sqlite3, os

AMP_DB = r'C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\app\data\amp.db'
SUPP_DB = r'C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\app\data\supplement.db'

def process():
    conn = sqlite3.connect(AMP_DB)
    conn.row_factory = sqlite3.Row

    # 1. 找出跨 source_folder 的同 seq_key+org_group 重複群組
    dup_groups = conn.execute("""
        SELECT seq_key, org_group,
               COUNT(*) as cnt,
               COUNT(DISTINCT source_folder) as folder_cnt,
               SUM(CASE WHEN source_folder = 'DBASSP' THEN 1 ELSE 0 END) as dbassp_cnt,
               SUM(CASE WHEN source_folder != 'DBASSP' THEN 1 ELSE 0 END) as other_cnt,
               GROUP_CONCAT(DISTINCT source_folder) as folders
        FROM records
        WHERE seq_key IS NOT NULL AND seq_key != ''
        GROUP BY seq_key, org_group
        HAVING COUNT(DISTINCT source_folder) > 1
    """).fetchall()

    print(f"Cross-folder dup groups: {len(dup_groups)}")
    with_dbassp = [g for g in dup_groups if g['dbassp_cnt'] > 0]
    without_dbassp = [g for g in dup_groups if g['dbassp_cnt'] == 0]
    print(f"  with DBASSP: {len(with_dbassp)} (keep DBASSP, move others to supplement)")
    print(f"  without DBASSP: {len(without_dbassp)} (keep all, no priority)")

    total_moved = sum(g['other_cnt'] for g in with_dbassp)
    print(f"  total records to move: {total_moved}")

    # 2. 建 supplement DB（20 欄，匹配 records 表的 20 個關鍵欄）
    if os.path.exists(SUPP_DB):
        os.remove(SUPP_DB)
    supp_conn = sqlite3.connect(SUPP_DB)
    supp_conn.execute("""
        CREATE TABLE supplement (
            rid INTEGER PRIMARY KEY,
            source_folder TEXT,
            source_file TEXT,
            src_tag TEXT,
            seq_key TEXT,
            seq_norm TEXT,
            org_group TEXT,
            org_label TEXT,
            org_zh TEXT,
            target_class TEXT,
            target_raw TEXT,
            virus_norm TEXT,
            assay_group TEXT,
            ind_family TEXT,
            value_num REAL,
            unit TEXT,
            concentration TEXT,
            reference TEXT,
            notes TEXT,
            dbaasp_id TEXT
        )
    """)

    # 3. 對有 DBASSP 的群組，把非 DBASSP 記錄移到 supplement
    move_count = 0
    for g in with_dbassp:
        rows = conn.execute("""
            SELECT rid, source_folder, source_file, src_tag,
                   seq_key, seq_norm,
                   org_group, org_label, org_zh,
                   target_class, target_raw, virus_norm,
                   assay_group, ind_family,
                   value_num, unit, concentration,
                   reference, notes, dbaasp_id
            FROM records
            WHERE seq_key = ? AND org_group = ? AND source_folder != 'DBASSP'
        """, (g['seq_key'], g['org_group'])).fetchall()
        for r in rows:
            supp_conn.execute("""
                INSERT INTO supplement (rid, source_folder, source_file, src_tag,
                    seq_key, seq_norm, org_group, org_label, org_zh,
                    target_class, target_raw, virus_norm,
                    assay_group, ind_family,
                    value_num, unit, concentration,
                    reference, notes, dbaasp_id)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (r['rid'], r['source_folder'], r['source_file'], r['src_tag'],
                  r['seq_key'], r['seq_norm'],
                  r['org_group'], r['org_label'], r['org_zh'],
                  r['target_class'], r['target_raw'], r['virus_norm'],
                  r['assay_group'], r['ind_family'],
                  r['value_num'], r['unit'], r['concentration'],
                  r['reference'], r['notes'], r['dbaasp_id']))
            conn.execute("DELETE FROM records WHERE rid = ?", (r['rid'],))
            move_count += 1

    conn.commit()
    supp_conn.commit()

    # 4. 更新 meta
    total_after = conn.execute("SELECT COUNT(*) as c FROM records").fetchone()['c']
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('dedup_count', ?)", (str(move_count),))
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('total_records_after_dedup', ?)", (str(total_after),))
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('supplement_records', ?)", (str(move_count),))
    conn.commit()

    # 5. 重建 FTS（跨 DB）
    FTS_DB = os.path.join(os.path.dirname(AMP_DB), 'fts.db')
    fts_conn = sqlite3.connect(FTS_DB)
    fts_conn.execute("ATTACH DATABASE ? AS amp", (AMP_DB,))
    fts_conn.execute("DELETE FROM records_fts")
    fts_conn.execute("""
        INSERT INTO records_fts (seq_key, name, notes, reference, target_raw,
            target_desc, organism_norm, target_class, chem_mod,
            peptide_class, dataset, url, owner_peptide_id, series_id, data_id)
        SELECT seq_key, name, notes, reference, target_raw,
            target_desc, organism_norm, target_class, chem_mod,
            peptide_class, dataset, url, owner_peptide_id, series_id, data_id
        FROM amp.records
        WHERE seq_key IS NOT NULL AND seq_key != ''
    """)
    fts_conn.commit()
    fts_conn.close()
    conn.close()
    supp_conn.close()

    print(f"\nDone!")
    print(f"  Moved to supplement: {move_count}")
    print(f"  Total records after dedup: {total_after}")
    print(f"  Supplement DB: {SUPP_DB}")
    print(f"  FTS rebuilt")

if __name__ == '__main__':
    process()
