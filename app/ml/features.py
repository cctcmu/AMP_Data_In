# -*- coding: utf-8 -*-
"""
features.py — 由 amp.db 產出「每胜肽一列」的特徵矩陣（供 Phase 0 ML）。

特徵群組
  * peptide_props 8 描述子：length, molecular_weight, net_charge(pH7),
    isoelectric_point, gravy, boman, hydrophobic_moment, aromatic_count
  * 20 標準胺基酸比例（aa_ratio_*）
  * MIC_best_ugml：該序列最低可解析 MIC（µg/ml；µM/M/mM/nM 依分子量換算；
    比較符號 > / >= 取下界，< / <= 取上界）
  * hc50_proxy_ugml：50% Hemolysis（Hemolysis 家族）或 HC50 家族之最低值；無則 NaN
  * n_records / n_orgs / orgs / sources
  * active_label：MIC_best_ugml <= active_threshold（預設 16）→ 1 否則 0；
    無可解析 MIC 者 = -1（不参训練）

用法（需 ml_venv：numpy/pandas）
  python ml\\features.py [amp.db 路徑]
"""
import os
import sys
import json
import sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.dirname(HERE)
sys.path.insert(0, APP_DIR)
import peptide_props

try:                       # 與 server/app 共用同一套活性值規則
    import activity as _activity
except ImportError:        # ML 端獨立執行時退化為舊行為
    _activity = None

DEFAULT_DB = os.path.join(APP_DIR, 'data', 'amp.db')
MIC_ACTIVE_UGML = 16.0
AA = 'ACDEFGHIKLMNPQRSTVWY'


def to_ugml(value_num, unit, mw):
    """value_num(字串) + unit + 分子量 → µg/ml float；無法換算回傳 None。"""
    if value_num in (None, ''):
        return None
    try:
        v = float(value_num)
    except (TypeError, ValueError):
        return None
    if v <= 0:
        return None
    u = (unit or '').strip()
    lu = u.lower().replace('µ', 'u')
    if lu in ('u/ml', 'ug/ml'):
        return v
    if u in ('mg/L',):
        return v                      # 1 mg/L == 1 µg/ml
    # 摩爾濃度 → µg/ml：mass(µg/ml) = c(mol/L) × mw(g/mol) × 1000
    molar = {'uM': 1e-6, 'mM': 1e-3, 'M': 1.0, 'nM': 1e-9}
    lu_molar = u.replace('µ', 'u')
    if lu_molar in molar:
        if not mw:
            return None
        return v * molar[lu_molar] * mw * 1000.0
    # 未知單位：數字合理（<1000）暫存原值，否則丟棄
    return v if v < 1000 else None


def cmp_adjust(v, cmp_norm):
    """界限值：'> / >= '＝下界（MIC 至少 v，保守取 v）；
    '< / <= '＝上界。回傳可代表值。Phase 0 統一取 v 本身。"""
    return v


def _value_ugml(row, mw, has_ugml):
    """單筆紀錄 → µg/ml。資料庫有預算欄位時直接取（已處理 0 值與莫耳濃度）。"""
    if has_ugml:
        return row['value_ugml']
    return to_ugml(row['value_num'], row['unit'], mw)


def build_features(db_path=DEFAULT_DB, active_threshold=MIC_ACTIVE_UGML):
    """回傳 (X, meta)。X 為 pandas.DataFrame，index=pid。"""
    import pandas as pd
    con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row

    peps = {r['pid']: r for r in con.execute(
        'SELECT pid, seq_key, seq_display, length FROM peptides')}

    # 1) 每序列分子量（µM 換算用）
    mw_by_sk = {}
    letters_by_sk = {}
    for sk, p in ((p['seq_key'], p) for p in peps.values()):
        letters = [c for c in sk.replace('|', '').upper() if c in AA]
        letters_by_sk.setdefault(sk, letters)
        if sk not in mw_by_sk:
            if _activity is not None:
                mw_by_sk[sk] = _activity.mw_for_conversion(sk)[0]
            else:
                mw_by_sk[sk] = peptide_props.molecular_weight(letters)

    # 2) 依序列聚合 MIC / HC50proxy / orgs / sources / n
    cols = {r[1] for r in con.execute('PRAGMA table_info(records)')}
    has_ugml = 'value_ugml' in cols
    agg = {}
    for r in con.execute(
            'SELECT seq_key, org_group, ind_family, indicator, value_num, '
            'unit, cmp_norm, source_folder%s FROM records ' % (
                ', value_ugml, is_valid, is_hc50' if has_ugml else '') +
            "WHERE value_num IS NOT NULL AND value_num != ''"):
        sk = r['seq_key']
        if sk is None:
            continue
        d = agg.setdefault(sk, {'mic': None, 'hc': None, 'orgs': set(),
                                'srcs': set(), 'n': 0})
        d['n'] += 1
        if r['org_group']:
            d['orgs'].add(r['org_group'])
        if r['source_folder']:
            d['srcs'].add(r['source_folder'])
        mw = mw_by_sk.get(sk) or 0.0
        if r['ind_family'] == 'MIC':
            val = _value_ugml(r, mw, has_ugml)
            if val is not None:
                val = cmp_adjust(val, r['cmp_norm'])
                d['mic'] = val if d['mic'] is None else min(d['mic'], val)
        elif _activity.is_hc50(r['ind_family'], r['indicator']) if _activity else (
                r['ind_family'] == 'HC50'
                or (r['ind_family'] == 'Hemolysis'
                    and (r['indicator'] or '').startswith('50%'))):
            val = _value_ugml(r, mw, has_ugml)
            if val is not None:
                d['hc'] = val if d['hc'] is None else min(d['hc'], val)
    con.close()

    # 3) 依 pid 組列
    rows = []
    for pid, p in peps.items():
        sk = p['seq_key']
        letters = letters_by_sk.get(sk, [])
        pr = peptide_props.compute(sk)
        a = agg.get(sk, {'mic': None, 'hc': None, 'orgs': set(),
                         'srcs': set(), 'n': 0})
        n = len(letters) or 1
        row = {
            'pid': pid, 'seq_key': sk, 'seq_display': p['seq_display'],
            'length': p['length'],
            'molecular_weight': pr.get('molecular_weight'),
            'net_charge': pr.get('net_charge'),
            'isoelectric_point': pr.get('isoelectric_point'),
            'gravy': pr.get('gravy'),
            'boman': pr.get('boman'),
            'hydrophobic_moment': pr.get('hydrophobic_moment'),
            'aromatic_count': pr.get('aromatic_count'),
            'n_records': a['n'],
            'n_orgs': len(a['orgs']),
            'orgs': ' '.join(sorted(a['orgs'])),
            'sources': ' '.join(sorted(a['srcs'])),
            'mic_best_ugml': a['mic'],
            'hc50_proxy_ugml': a['hc'],
        }
        for aa in AA:
            row[f'aa_ratio_{aa}'] = letters.count(aa) / n
        rows.append(row)

    X = pd.DataFrame(rows).set_index('pid')

    X['has_mic'] = X['mic_best_ugml'].notna()
    X['active_label'] = (
        X.loc[X['has_mic'], 'mic_best_ugml'] <= active_threshold).astype(int)
    X.loc[~X['has_mic'], 'active_label'] = -1

    meta = {
        'db': db_path, 'n_peptides': int(len(X)),
        'n_with_mic': int(X['has_mic'].sum()),
        'n_active': int((X['active_label'] == 1).sum()),
        'n_inactive': int((X['active_label'] == 0).sum()),
        'n_no_mic': int((X['active_label'] == -1).sum()),
        'active_rate_among_mic': round(
            int((X['active_label'] == 1).sum()) / max(1, int(X['has_mic'].sum())), 4),
        'n_with_hc50proxy': int(X['hc50_proxy_ugml'].notna().sum()),
        'active_threshold_ugml': active_threshold,
        'feature_cols': [c for c in X.columns if c not in
                         ('seq_key', 'seq_display', 'orgs', 'sources',
                          'has_mic', 'active_label', 'mic_best_ugml',
                          'hc50_proxy_ugml')],
    }
    return X, meta


if __name__ == '__main__':
    db = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_DB
    X, meta = build_features(db)
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    print('\nX shape:', X.shape)
    fc = meta['feature_cols']
    print('feature cols (first 20):', fc[:20])
    out = os.path.normpath(os.path.join(HERE, '..', 'exports',
                                        'peptide_features_phase0.csv'))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    X.to_csv(out)
    print('\nsaved ->', out)
