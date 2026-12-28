# -*- coding: utf-8 -*-
"""
migrate_activity.py — 就地補上 records.value_ugml / value_note / is_valid
------------------------------------------------------------------
不改動既有原始欄位（value_text / value_num / value_min_text / value_max_text），
只新增三個衍生欄位並回填，讓「最佳 MIC、SI、排序、統計」都改用 µg/ml
且排除 0/負值（規則見 activity.py）。可重複執行（idempotent）。

  python app/migrate_activity.py            # 執行
  python app/migrate_activity.py --dry-run  # 只統計不寫入
"""
import argparse
import collections
import os
import sqlite3
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import activity
import peptide_props

DB_PATH = os.path.join(HERE, 'data', 'amp.db')

_COLS = (
    ('value_ugml', 'REAL'),
    ('value_note', 'TEXT'),
    ('is_valid', 'INTEGER'),
    ('is_hc50', 'INTEGER'),
)


def ensure_columns(con, dry_run=False):
    have = {r[1] for r in con.execute('PRAGMA table_info(records)')}
    for name, typ in _COLS:
        if name not in have:
            if dry_run:
                print('[dry] would add column records.%s %s' % (name, typ))
            else:
                con.execute('ALTER TABLE records ADD COLUMN %s %s' % (name, typ))
                print('added column records.%s %s' % (name, typ))
    if dry_run:
        return
    con.execute('CREATE INDEX IF NOT EXISTS idx_rec_ugml '
                'ON records(ind_family, org_group, value_ugml)')
    con.execute('CREATE INDEX IF NOT EXISTS idx_rec_valid ON records(is_valid)')
    con.execute('CREATE INDEX IF NOT EXISTS idx_rec_hc50 ON records(is_hc50)')
    con.commit()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=DB_PATH)
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args(argv)

    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    con = sqlite3.connect(args.db)
    con.row_factory = sqlite3.Row
    ensure_columns(con, args.dry_run)

    mw_cache = {}

    def mw_of(key):
        if key not in mw_cache:
            mw_cache[key] = activity.mw_for_conversion(key)
        return mw_cache[key]

    rows = con.execute(
        'SELECT rid, seq_key, ind_family, indicator, value_num, value_max_text, unit '
        'FROM records').fetchall()
    notes = collections.Counter()
    updates = []
    for r in rows:
        key = r['seq_key'] or ''
        mw, partial = mw_of(key)
        ugml, note, invalid = activity.value_rows(
            r['value_num'], r['value_max_text'], r['unit'], mw)
        if ugml is not None and partial:
            note = 'mw_partial'
        notes[note or invalid or 'ok'] += 1
        hc = 1 if activity.is_hc50(r['ind_family'], r['indicator']) else 0
        updates.append((ugml, note or invalid, 1 if ugml is not None else 0, hc, r['rid']))

    n_valid = sum(1 for u in updates if u[2])
    print('rows=%d valid=%d invalid=%d' % (len(rows), n_valid, len(rows) - n_valid))
    for k, v in notes.most_common():
        print('  %-22s %d' % (k, v))

    if args.dry_run:
        print('[dry] no writes')
        return 0

    con.executemany('UPDATE records SET value_ugml=?, value_note=?, is_valid=?, '
                    'is_hc50=? WHERE rid=?', updates)
    con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES "
                "('value_ugml_migrated_at', datetime('now','localtime'))")
    con.commit()
    con.execute('VACUUM')
    con.commit()
    con.close()
    print('done: %s' % args.db)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
