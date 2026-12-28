import sqlite3

conn = sqlite3.connect(r'C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\app\data\amp.db')
conn.row_factory = sqlite3.Row

# src_tag 分佈
print('=== src_tag distribution ===')
rows = conn.execute("SELECT src_tag, COUNT(*) as c FROM records GROUP BY src_tag ORDER BY c DESC").fetchall()
for r in rows:
    print(f"  {r['src_tag']}: {r['c']}")

# org_group 分佈
print()
print('=== org_group (top 20) ===')
rows = conn.execute("SELECT org_group, org_label, COUNT(*) as c FROM records WHERE org_group != '' GROUP BY org_group, org_label ORDER BY c DESC LIMIT 20").fetchall()
for r in rows:
    print(f"  {r['org_group']} ({r['org_label']}): {r['c']}")

# 看同一 seq_norm + org_group 有多個 src_tag 的例子
print()
print('=== duplicate seq_norm + org_group (top 10) ===')
rows = conn.execute("""
    SELECT seq_norm, org_group, COUNT(*) as cnt, GROUP_CONCAT(DISTINCT src_tag) as tags
    FROM records
    WHERE seq_norm IS NOT NULL AND seq_norm != ''
    GROUP BY seq_norm, org_group
    HAVING COUNT(*) > 1
    ORDER BY cnt DESC
    LIMIT 10
""").fetchall()
for r in rows:
    print(f"  {r['seq_norm'][:40]}... {r['org_group']}: {r['cnt']} records, tags={r['tags']}")
