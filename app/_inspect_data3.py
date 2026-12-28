import sqlite3

conn = sqlite3.connect(r'C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\app\data\amp.db')
conn.row_factory = sqlite3.Row

# 看 source_folder 分佈
print('=== source_folder distribution ===')
rows = conn.execute("SELECT source_folder, COUNT(*) as c FROM records GROUP BY source_folder ORDER BY c DESC").fetchall()
for r in rows:
    print(f"  {r['source_folder']}: {r['c']}")

# 看 source_file 分佈
print()
print('=== source_file (top 30) ===')
rows = conn.execute("SELECT source_file, COUNT(*) as c FROM records GROUP BY source_file ORDER BY c DESC LIMIT 30").fetchall()
for r in rows:
    print(f"  {r['source_file']}: {r['c']}")

# 看 dbaasp_id 在哪些 source_folder
print()
print('=== dbaasp_id by source_folder ===')
rows = conn.execute("""
    SELECT source_folder, COUNT(*) as total,
           SUM(CASE WHEN dbaasp_id IS NOT NULL AND dbaasp_id != '' THEN 1 ELSE 0 END) as has_dbaasp
    FROM records GROUP BY source_folder ORDER BY total DESC
""").fetchall()
for r in rows:
    print(f"  {r['source_folder']}: total={r['total']}, has_dbaasp={r['has_dbaasp']}")
