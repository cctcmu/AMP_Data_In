import sqlite3, os, glob

for db in glob.glob(r'C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\*.db') + glob.glob(r'C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\app\*.db') + glob.glob(r'C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\app\data\*.db'):
    try:
        conn = sqlite3.connect(db)
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        size = os.path.getsize(db)
        print(f"{os.path.basename(db)} ({size//1024}KB): {tables[:10]}")
        conn.close()
    except Exception as e:
        print(f"{db}: ERROR {e}")
