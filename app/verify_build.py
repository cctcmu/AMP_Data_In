# -*- coding: utf-8 -*-
"""
索引重建驗證工具
------------------------------------------------------------------
以既有 ``amp.db`` 為 ground truth，逐表逐欄比對重建結果。

  python verify_build.py app\\data\\amp.db app\\data\\amp_rebuilt.db

回傳 0 表示完全一致，1 表示有差異（並列出差異摘要）。
"""
import os
import sqlite3
import sys

TABLES = ('files', 'records', 'peptides', 'id_index', 'kmer_index',
          'peptide_segments', 'meta')

# 這些表是「集合型」索引，列順序不影響查詢結果，比對時排序後再比。
UNORDERED = ('id_index', 'kmer_index', 'peptide_segments')


def _rows(con, table, order_by):
    cur = con.execute('SELECT * FROM %s ORDER BY %s' % (table, order_by))
    cols = [d[0] for d in cur.description]
    return cols, cur.fetchall()


def compare(ref_path, new_path, verbose=True, limit=12):
    ref = sqlite3.connect('file:%s?mode=ro' % ref_path.replace('\\', '/'), uri=True)
    new = sqlite3.connect('file:%s?mode=ro' % new_path.replace('\\', '/'), uri=True)
    ok = True
    try:
        for table in TABLES:
            rc, rr = _rows(ref, table, 'rowid')
            nc, nr = _rows(new, table, 'rowid')
            if rc != nc:
                print('[%s] 欄位不一致' % table)
                print('   參考:', rc)
                print('   重建:', nc)
                ok = False
                continue
            if len(rr) != len(nr):
                print('[%s] 筆數不一致：參考 %d / 重建 %d' % (table, len(rr), len(nr)))
                ok = False
                continue
            if table in UNORDERED:
                rr = sorted(rr, key=lambda r: tuple(str(x) for x in r))
                nr = sorted(nr, key=lambda r: tuple(str(x) for x in r))
            if table == 'meta':
                rmap = {k: v for k, v in rr if k != 'built_at'}
                nmap = {k: v for k, v in nr if k != 'built_at'}
                diff_cols = {}
                for k in sorted(set(rmap) | set(nmap)):
                    if rmap.get(k) != nmap.get(k):
                        diff_cols[k] = [(0, rmap.get(k), nmap.get(k))]
                rr = [(k, v) for k, v in sorted(rmap.items())]
                nr = [(k, v) for k, v in sorted(nmap.items())]
                if diff_cols:
                    ok = False
                    print('[meta] 有差異（built_at 為建置時間，已忽略）')
                    for col, items in diff_cols.items():
                        for idx, x, y in items[:limit]:
                            print('      %-14s 參考=%r  重建=%r' % (col, x, y))
                else:
                    if verbose:
                        print('[meta] 一致（%d 列，built_at 已忽略）' % len(rr))
                continue
            diff_cols = {}
            shown = 0
            for i, (a, b) in enumerate(zip(rr, nr)):
                if a == b:
                    continue
                for j, (x, y) in enumerate(zip(a, b)):
                    if x != y:
                        diff_cols.setdefault(rc[j], []).append((i, x, y))
            if diff_cols:
                ok = False
                n_diff = sum(len(v) for v in diff_cols.values())
                print('[%s] 有差異（%d 個欄位值）' % (table, n_diff))
                for col, items in diff_cols.items():
                    print('   欄位 %-16s 不一致 %d 筆' % (col, len(items)))
                    for idx, x, y in items[:limit]:
                        print('      #%d  參考=%r  重建=%r' % (idx, x, y))
            else:
                if verbose:
                    print('[%s] 一致（%d 列）' % (table, len(rr)))
    finally:
        ref.close()
        new.close()
    return ok


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 2:
        print(__doc__)
        return 2
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ref, new = argv
    for p in (ref, new):
        if not os.path.exists(p):
            print('找不到檔案：%s' % p)
            return 2
    ok = compare(ref, new)
    print()
    print('結果：%s' % ('完全一致' if ok else '存在差異'))
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
