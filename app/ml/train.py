# -*- coding: utf-8 -*-
"""
train.py — Phase 0 基線模型：預測 (胜肽 × 菌種) 的 MIC（log10 µg/ml）。

設計
  * 樣本＝records 中 ind_family='MIC' 且 value_num>0 的 (seq_key, org_group) 對
  * 特徵＝序列 8 描述子 + 20 aa 比例 + n_records/n_orgs + top40 3-mer 占比
          + 菌種 one-hot + 界限值旗標（cmp_norm 是否 '<'/'>'）
  * 目標＝log10(MIC µg/ml)
  * 切分＝5-mer 聯集聚類（union-find）防序列洩漏；
          訓練池 EC/PA/SA 80/20 依聚類切 train/val；NTM/MTB 全數留出（跨菌種）
  * 模型＝LightGBM 回歸（兩版：val 版評估用、all 版部署用）
  * 評估＝log10 尺度 RMSE/MAE/R²＋Top-N active 召回（NTM/MTB 留出）
  * XAI＝SHAP TreeExplainer 全局重要性（top 20 特徵 + top 3-mer）

用法（ml_venv）
  python ml\\train.py
產出
  app\\data\\models\\mic_lgbm_val.joblib / mic_lgbm_all.joblib
  app\\data\\models\\manifest.json
  app\\ml\\ml_results.json（評估摘要）
"""
import os
import sys
import json
import math
import random
import sqlite3
import time

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.dirname(HERE)
sys.path.insert(0, APP_DIR)
import peptide_props

DB = os.path.join(APP_DIR, 'data', 'amp.db')
MODELS = os.path.join(APP_DIR, 'data', 'models')
TRAIN_ORGS = ['EC', 'PA', 'SA']
HOLD_ORGS = ['NTM', 'MTB']
ORGS = TRAIN_ORGS + HOLD_ORGS + ['HC']
TOP_KMER = 40
KMER_N = 3
ACTIVE_UGML = 16.0
SEED = 20261202


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def load_pairs():
    con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        """SELECT seq_key, org_group, unit, cmp_norm, value_num
           FROM records
           WHERE ind_family='MIC'
             AND value_num IS NOT NULL AND value_num != ''
             AND org_group IN ('EC','PA','SA','NTM','MTB')"""
    ).fetchall()
    con.close()
    # µM/mM/M/nM 換算需要分子量：先收集涉及序列
    sks = sorted({r['seq_key'] for r in rows if r['seq_key']})
    aa = 'ACDEFGHIKLMNPQRSTVWY'
    mw = {sk: peptide_props.molecular_weight(
             [c for c in sk.replace('|', '').upper() if c in aa])
          for sk in sks}

    molar_factor = {'uM': 1e-6, 'mM': 1e-3, 'M': 1.0, 'nM': 1e-9}
    pairs = []
    for r in rows:
        v = _f(r['value_num'])
        if v is None or v <= 0:
            continue
        u = (r['unit'] or '').strip().replace('µ', 'u')
        m = mw.get(r['seq_key']) or 0.0
        if u in ('u/ml', 'ug/ml'):
            pass
        elif u in ('mg/l',):
            pass
        elif u in molar_factor:
            if not m:
                continue
            v = v * molar_factor[u] * m * 1000.0
        else:
            if v >= 1000:
                continue
        if v <= 0:
            continue
        pairs.append({
            'seq_key': r['seq_key'], 'org': r['org_group'],
            'ugml': v, 'logmic': math.log10(v),
            'bounded': (r['cmp_norm'] or '').strip() in ('>', '>='),
            'n_records': None,
        })
    return pairs, mw


def kmer_fractions(seq):
    s = seq.replace('|', '').upper()
    n = len(s)
    if n < KMER_N:
        return {}
    from collections import Counter
    cnt = Counter(s[i:i + KMER_N] for i in range(n - KMER_N + 1))
    tot = sum(cnt.values())
    return {k: c / tot for k, c in cnt.items()}


def build_features():
    """回傳 (pairs 填好特徵, X_df-like list, col_names, cluster_of_seq)。"""
    import numpy as np
    pairs, mw = load_pairs()
    # 序列級特徵
    seq_feat = {}
    for sk in sorted({p['seq_key'] for p in pairs}):
        letters = [c for c in sk.replace('|', '').upper()
                   if c in 'ACDEFGHIKLMNPQRSTVWY']
        pr = peptide_props.compute(sk)
        kf = kmer_fractions(sk)
        seq_feat[sk] = [
            pr.get('length') or 0, pr.get('molecular_weight') or 0,
            pr.get('net_charge') or 0, pr.get('isoelectric_point') or 0,
            pr.get('gravy') or 0, pr.get('boman') or 0,
            pr.get('hydrophobic_moment') or 0, pr.get('aromatic_count') or 0,
            kf,
        ]
    # top KMER 3-mer（全庫頻率）
    from collections import Counter
    glob = Counter()
    for sk, v in seq_feat.items():
        glob.update(v[8])
    top = [k for k, _ in glob.most_common(TOP_KMER)]
    # 每序列紀錄數
    con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)
    nrec = dict(con.execute(
        'SELECT seq_key, COUNT(*) FROM records WHERE seq_key IS NOT NULL GROUP BY 1'))
    norg = dict(con.execute(
        'SELECT seq_key, COUNT(DISTINCT org_group) FROM records '
        'WHERE seq_key IS NOT NULL GROUP BY 1'))
    con.close()
    for p in pairs:
        sk = p['seq_key']
        p['n_records'] = nrec.get(sk, 0)
        p['n_orgs'] = norg.get(sk, 0)

    base = ['length', 'molecular_weight', 'net_charge', 'isoelectric_point',
            'gravy', 'boman', 'hydrophobic_moment', 'aromatic_count',
            'n_records', 'n_orgs']
    kcols = [f'km3_{k}' for k in top]
    orgs_col = [f'org_{o}' for o in ORGS]
    cols = base + kcols + orgs_col + ['bounded']

    X = []
    y = []
    meta = []
    for p in pairs:
        f0 = seq_feat[p['seq_key']]
        row = f0[:8] + [p['n_records'], p['n_orgs']]
        row += [f0[8].get(k, 0.0) for k in top]
        row += [1.0 if p['org'] == o else 0.0 for o in ORGS]
        row += [1.0 if p['bounded'] else 0.0]
        X.append(row)
        y.append(p['logmic'])
        meta.append(p)
    return X, y, meta, cols, top, mw


def cluster_seqs(seq_keys):
    """5-mer union-find：同 5-mer 的序列並入同 cluster（防近親洩漏）。"""
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    km_seen = {}
    for sk in seq_keys:
        s = sk.replace('|', '').upper()
        for i in range(max(1, len(s) - 4)):
            km = s[i:i + 5]
            if km in km_seen:
                union(km_seen[km], sk)
            else:
                km_seen[km] = sk
    groups = {}
    for sk in seq_keys:
        groups.setdefault(find(sk), set()).add(sk)
    return list(groups.values())


def split_by_cluster(clusters, pairs_by_seq, frac=0.8, seed=SEED):
    """依 cluster 整群切 train/val（以 pair 數加權）。

    回傳 (train_seqs, val_seqs)，各為 seq_key 集合；整個 5-mer cluster 整群
    放同一側，避免近親序列跨 train/val 造成洩漏。
    """
    rng = random.Random(seed)
    order = sorted(clusters, key=lambda c: -len(c))
    rng.shuffle(order)
    csize = [sum(len(pairs_by_seq.get(sk, [])) for sk in c) for c in order]
    total = sum(csize)
    if total == 0:
        first = clusters[0] if clusters else set()
        return first, set()
    target = int(total * frac)
    acc = 0
    train_seqs, val_seqs = set(), set()
    for c, sz in zip(order, csize):
        if acc < target:
            train_seqs |= c
            acc += sz
        else:
            val_seqs |= c
    return train_seqs, val_seqs


def evaluate(model, Xv, yv, label=''):
    import numpy as np
    pred = model.predict(Xv)
    e = np.asarray(pred) - np.asarray(yv)
    rmse = float(math.sqrt(float((e ** 2).mean())))
    mae = float(abs(e).mean())
    ss_res = float((e ** 2).sum())
    ss_tot = float(((np.asarray(yv) - np.mean(yv)) ** 2).sum())
    r2 = 1 - ss_res / ss_tot if ss_tot else float('nan')
    return {'label': label, 'n': len(yv), 'rmse_log10': rmse,
            'mae_log10': mae, 'r2': r2,
            'rmse_fold_x': 10 ** rmse, 'mae_fold_x': 10 ** mae}


def topn_recall(model, Xv, yv, n=50):
    """Top-N 預測最低 MIC 中，真正 active（≤16 µg/ml）的比例。"""
    import numpy as np
    pred = model.predict(Xv)
    idx = list(np.argsort(pred))[:n]
    truth_active = [i for i in range(len(yv)) if yv[i] <= math.log10(ACTIVE_UGML)]
    hits = sum(1 for i in idx if i in set(truth_active))
    return {'top_n': n, 'active_in_topn': hits,
            'active_base_rate': len(truth_active) / max(1, len(yv))}


def main():
    import numpy as np
    import lightgbm as lgb
    import joblib

    t0 = time.time()
    print('[1/6] build features ...')
    X, y, meta, cols, top, mw = build_features()
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    org_i = {o: 8 + TOP_KMER + i for i, o in enumerate(ORGS)}
    seq_of = [m['seq_key'] for m in meta]
    print(f'  pairs={len(meta)}  cols={len(cols)}')

    print('[2/6] 5-mer clustering ...')
    uniq_seqs = sorted(set(seq_of))
    clusters = cluster_seqs(uniq_seqs)
    pairs_by_seq = {}
    for i, m in enumerate(meta):
        if m['org'] in TRAIN_ORGS:
            pairs_by_seq.setdefault(m['seq_key'], []).append(i)
    train_seqs, val_seqs = split_by_cluster(
        clusters, pairs_by_seq, frac=0.8, seed=SEED)
    ti = np.array([i for i in range(len(meta))
                   if meta[i]['org'] in TRAIN_ORGS and meta[i]['seq_key'] in train_seqs])
    vi = np.array([i for i in range(len(meta))
                   if meta[i]['org'] in TRAIN_ORGS and meta[i]['seq_key'] in val_seqs])
    hi = np.array([i for i in range(len(meta)) if meta[i]['org'] in HOLD_ORGS])
    print(f'  clusters={len(clusters)} train_pairs={len(ti)} '
          f'val_pairs={len(vi)} heldout(NTM/MTB)={len(hi)}')

    print('[3/6] train LightGBM (val model) ...')
    params = dict(objective='regression_l1', n_estimators=600,
                  learning_rate=0.05, num_leaves=63, min_child_samples=30,
                  subsample=0.9, subsample_freq=1, colsample_bytree=0.9,
                  random_state=SEED, n_jobs=4, verbose=-1)
    model_val = lgb.LGBMRegressor(**params)
    model_val.fit(X[ti], y[ti])

    print('[4/6] evaluate ...')
    ev_train = evaluate(model_val, X[ti], y[ti], 'train')
    ev_val = evaluate(model_val, X[vi], y[vi], 'val(5mer-heldout)')
    ev_hold = evaluate(model_val, X[hi], y[hi], 'heldout(NTM+MTB)')
    rec_val = topn_recall(model_val, X[vi], y[vi], 50)
    rec_hold = topn_recall(model_val, X[hi], y[hi], 50)
    for e in (ev_train, ev_val, ev_hold):
        print(' ', e)
    print('  top50 val:', rec_val, ' top50 holdout:', rec_hold)

    print('[5/6] train all-pool model (deploy) ...')
    both = np.concatenate([ti, vi])
    model_all = lgb.LGBMRegressor(**params)
    model_all.fit(X[both], y[both])

    print('[6/6] SHAP global ...')
    import shap
    exp = shap.TreeExplainer(model_val)
    sample_n = min(2000, len(ti))
    shap_vals = exp.shap_values(X[ti][:sample_n])
    imp = np.abs(shap_vals).mean(axis=0)
    order = np.argsort(imp)[::-1]
    top20 = [(cols[j], round(float(imp[j]), 4)) for j in order[:20]]
    km_imp = [(cols[j], round(float(imp[j]), 4)) for j in order
              if cols[j].startswith('km3_')][:15]
    print('  top10:', [t[0] for t in top20[:10]])
    print('  top kmer:', [t[0].replace('km3_', '') for t in km_imp[:10]])

    os.makedirs(MODELS, exist_ok=True)
    joblib.dump(model_val, os.path.join(MODELS, 'mic_lgbm_val.joblib'))
    joblib.dump(model_all, os.path.join(MODELS, 'mic_lgbm_all.joblib'))
    manifest = {
        'created': time.strftime('%Y-%m-%d %H:%M:%S'),
        'target': 'log10(MIC µg/ml) for (peptide, organism)',
        'features': cols, 'top3mer': top,
        'n_pairs': len(meta), 'n_features': len(cols),
        'orgs_train': TRAIN_ORGS, 'orgs_holdout': HOLD_ORGS,
        'active_threshold_ugml': ACTIVE_UGML,
        'evals': [ev_train, ev_val, ev_hold, rec_val, rec_hold],
        'shap_top20': top20, 'shap_top_kmer': km_imp,
        'seed': SEED,
    }
    with open(os.path.join(MODELS, 'manifest.json'), 'w', encoding='utf-8') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    with open(os.path.join(HERE, 'ml_results.json'), 'w', encoding='utf-8') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f'\nDONE in {time.time()-t0:.0f}s  -> {MODELS}\\manifest.json')


if __name__ == '__main__':
    main()
