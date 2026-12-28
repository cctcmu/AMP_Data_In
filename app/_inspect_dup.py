import sqlite3

conn = sqlite3.connect(r'C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\app\data\amp.db')
conn.row_factory = sqlite3.Row

# 看有 DBASSP 的重複群組例子（同 seq_key + org_group + ind_family，跨 source_folder）
print('=== dup groups: same seq+org+ind_family, multiple source_folders ===')
rows = conn.execute("""
    SELECT seq_key, org_group, ind_family,
           COUNT(*) as cnt,
           SUM(CASE WHEN source_folder = 'DBASSP' THEN 1 ELSE 0 END) as dbassp_cnt,
           SUM(CASE WHEN source_folder != 'DBASSP' THEN 1 ELSE 0 END) as other_cnt,
           GROUP_CONCAT(DISTINCT source_folder) as folders
    FROM records
    WHERE seq_key IS NOT NULL AND seq_key != ''
    GROUP BY seq_key, org_group, ind_family
    HAVING COUNT(*) > 1 AND SUM(CASE WHEN source_folder != 'DBASSP' THEN 1 ELSE 0 END) > 0
    ORDER BY other_cnt DESC
    LIMIT 10
""").fetchall()
for r in rows:
    print(f"  {r['seq_key'][:30]}... {r['org_group']}/{r['ind_family']}: cnt={r['cnt']}, dbassp={r['dbassp_cnt']}, other={r['other_cnt']}, folders={r['folders']}")

# 沒有跨 source_folder 的重複（同 folder 內重複）
print()
print('=== dup groups: same seq+org+ind_family, single source_folder only ===')
rows = conn.execute("""
    SELECT seq_key, org_group, ind_family, source_folder,
           COUNT(*) as cnt
    FROM records
    WHERE seq_key IS NOT NULL AND seq_key != ''
    GROUP BY seq_key, org_group, ind_family, source_folder
    HAVING COUNT(*) > 1
    ORDER BY cnt DESC
    LIMIT 10
""").fetchall()
for r in rows:
    print(f"  {r['seq_key'][:30]}... {r['org_group']}/{r['ind_family']} [{r['source_folder']}]: cnt={r['cnt']}")

# 同 seq_key + org_group 跨不同 assay_group（同資料來源不同 assay 類型）
print()
print('=== same seq+org, multiple assay_groups (top 10) ===')
rows = conn.execute("""
    SELECT seq_key, org_group, source_folder,
           COUNT(*) as cnt,
           COUNT(DISTINCT assay_group) as assay_cnt,
           GROUP_CONCAT(DISTINCT assay_group) as assays
    FROM records
    WHERE seq_key IS NOT NULL AND seq_key != ''
    GROUP BY seq_key, org_group, source_folder
    HAVING COUNT(DISTINCT assay_group) > 1
    ORDER BY cnt DESC
    LIMIT 10
""").fetchall()
for r in rows:
    print(f"  {r['seq_key'][:25]}... {r['org_group']} [{r['source_folder']}]: cnt={r['cnt']}, assays={r['assays'][:60]}")
