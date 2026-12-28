import sqlite3

conn = sqlite3.connect(r'C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\app\data\amp.db')
conn.row_factory = sqlite3.Row

# 看 dbaasp_id 分佈
print('=== dbaasp_id distribution ===')
rows = conn.execute("SELECT dbaasp_id, COUNT(*) as c FROM records GROUP BY dbaasp_id ORDER BY c DESC LIMIT 20").fetchall()
for r in rows:
    print(f"  {r['dbaasp_id']}: {r['c']}")

# 看 assay_group 分佈
print()
print('=== assay_group distribution ===')
rows = conn.execute("SELECT assay_group, COUNT(*) as c FROM records WHERE assay_group != '' GROUP BY assay_group ORDER BY c DESC LIMIT 30").fetchall()
for r in rows:
    print(f"  {r['assay_group']}: {r['c']}")

# 看 src_tag 裡有沒有 DBASSP
print()
print('=== src_tag containing DBASSP ===')
rows = conn.execute("SELECT DISTINCT src_tag FROM records WHERE src_tag LIKE '%DBASSP%' OR src_tag LIKE '%dbaasp%'").fetchall()
for r in rows:
    print(f"  {r['src_tag']}")

# 看 meta 表
print()
print('=== meta ===')
rows = conn.execute("SELECT * FROM meta").fetchall()
for r in rows:
    print(f"  {dict(r)}")
