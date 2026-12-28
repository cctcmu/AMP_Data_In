# -*- coding: utf-8 -*-
"""
amp_fts.py — 全文搜尋（FTS5，獨立索引檔，不改動 amp.db）
------------------------------------------------------------------
在 app/data/fts.db 建立一份 contentless 全文索引，涵蓋 records 的
自由文字欄位（名稱、備註、參考文獻、目標描述、菌種、化學修飾、肽主名、
資料集、網址、各類編號）。查詢時回傳相符的 seq_key 集合，再由主庫
（amp.db）組回胜肽明細。

設計原則：
  * 不修改 amp.db，索引獨立存放，可隨時刪除重建。
  * 純標準函式庫（sqlite3 內建 FTS5）。
  * 多關鍵字預設 AND（全部命中），無結果時自動退階為 OR。
"""
import os
import re
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
FTS_DB = os.path.join(HERE, 'data', 'fts.db')

# 納入全文索引的自由文字欄位（第一欄 seq_key 為對應鍵，UNINDEXED）
FTS_COLS = [
    'name', 'notes', 'reference', 'target_raw', 'target_desc',
    'organism_norm', 'target_class', 'chem_mod', 'peptide_class',
    'dataset', 'url', 'owner_peptide_id', 'series_id', 'data_id',
]

_STOPWORDS = {
    'a', 'an', 'the', 'and', 'or', 'of', 'in', 'on', 'for', 'with',
    'to', 'from', 'by', 'at', 'is', 'are', 'was', 'were', 'be', 'been',
    'et', 'al',
}


def _term(t):
    """把單一關鍵字轉成安全的 FTS5 token（前綴比對）。"""
    t = re.sub(r'[^\w\u4e00-\u9fff.-]', '', t)
    if not t:
        return None
    return f'"{t}"*'


def exists():
    return os.path.isfile(FTS_DB)


def build(src_db_path, progress=None):
    """從主庫重建全文索引；回傳索引的 seq_key 數。"""
    src = sqlite3.connect(src_db_path)
    src.row_factory = sqlite3.Row
    n = src.execute('SELECT COUNT(*) FROM records').fetchone()[0]
    dst = sqlite3.connect(FTS_DB)
    dst.execute('DROP TABLE IF EXISTS records_fts')
    colspec = ', '.join(['seq_key UNINDEXED'] + FTS_COLS)
    dst.execute(f'CREATE VIRTUAL TABLE records_fts USING fts5({colspec})')
    q = f"SELECT seq_key, {', '.join(FTS_COLS)} FROM records"
    cur = src.execute(q)
    ph = ','.join(['?'] * (len(FTS_COLS) + 1))
    batch, count = [], 0
    for row in cur:
        batch.append(tuple(row))
        count += 1
        if len(batch) >= 2000:
            dst.executemany(f'INSERT INTO records_fts VALUES ({ph})', batch)
            batch = []
            if progress:
                progress(count, n)
    if batch:
        dst.executemany(f'INSERT INTO records_fts VALUES ({ph})', batch)
        if progress:
            progress(count, n)
    dst.commit()
    dst.execute('INSERT INTO records_fts(records_fts) VALUES(\'optimize\')')
    dst.commit()
    dst.close()
    src.close()
    return count


def _clean_query(q):
    """把查詢字串拆成 FTS5 關鍵字；回傳 (terms, matchexpr_and, matchexpr_or)。"""
    terms = []
    for raw in re.split(r'\s+', (q or '').strip()):
        raw = raw.strip().strip('"\'')
        if not raw:
            continue
        low = raw.lower()
        if low in _STOPWORDS:
            continue
        tk = _term(raw)
        if tk:
            terms.append(tk)
    and_expr = ' AND '.join(terms) if terms else ''
    or_expr = ' OR '.join(terms) if terms else ''
    return terms, and_expr, or_expr


def search(q, limit=200, src_db_path=None):
    """全文搜尋；回傳相符的 seq_key 列表（依 bm25 相關性排序）。"""
    if not exists():
        return [], False
    terms, and_expr, or_expr = _clean_query(q)
    if not terms:
        return [], False
    db = sqlite3.connect(FTS_DB)
    keys, used_and = [], True
    try:
        # 每個 seq_key 可能對應多筆 records，故拉取較多列再去重。
        fetch = max(limit * 8, 400)
        rows = db.execute(
            'SELECT seq_key FROM records_fts WHERE records_fts MATCH ? '
            'ORDER BY rank LIMIT ?', (and_expr, fetch)).fetchall()
        if not rows and or_expr and or_expr != and_expr:
            used_and = False
            rows = db.execute(
                'SELECT seq_key FROM records_fts WHERE records_fts MATCH ? '
                'ORDER BY rank LIMIT ?', (or_expr, fetch)).fetchall()
        seen = set()
        for r in rows:
            k = r[0]
            if k and k not in seen:
                seen.add(k)
                keys.append(k)
            if len(keys) >= limit:
                break
    except sqlite3.OperationalError:
        keys = []
    finally:
        db.close()
    return keys, used_and


if __name__ == '__main__':
    import sys
    import time
    db = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'data', 'amp.db')
    t0 = time.time()

    def _p(c, n):
        if c % 20000 == 0 or c == n:
            print(f'  ... {c}/{n} rows ({time.time()-t0:.1f}s)', flush=True)

    print(f'建置全文索引 -> {FTS_DB}')
    n = build(db, progress=_p)
    print(f'完成：{n} 筆記錄，費時 {time.time()-t0:.1f}s')
