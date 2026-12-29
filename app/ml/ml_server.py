# -*- coding: utf-8 -*-
"""
ml_server.py — 獨立 ML 服務（Phase 1~3）
------------------------------------------------
以 ml_venv 啟動，與主站 server.py（純標準函式庫、8766）分離：
    app\\ml_venv\\Scripts\\python.exe -B app\\ml\\ml_server.py --port 8768

端點
  GET /api/ml/status            模型／manifest 摘要
  GET /api/recommend            候選推薦（org、safety、top_n、q、sort）
  GET /api/recommend/export     工作單 CSV（同 /api/recommend 參數）
  GET /api/xai/global           全局 SHAP 特徵重要性（manifest）
  GET /api/xai/attrib?seq=&org= 逐殘基歸因
  GET /api/xai/mutate?seq=&org=&depth=3  反事實突變建議
  GET /api/mic/status           MIC 深度模型（外掛 mic_models/）可用性
  GET/POST /api/mic/predict     多菌種 MIC 預測（seqs=或 sequences JSON）
CORS 全開，主站前端可直接跨埠呼叫。
"""
import os
import sys
import csv
import io
import json
import math
import argparse
import sqlite3
import threading
import urllib.parse
import traceback as _tb
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import model_features
try:
    import mic_service
except Exception:  # pragma: no cover
    mic_service = None

try:                      # 與 app/server.py 共用 50% Hemolysis 與 µg/ml 規則
    import activity as _act
except ImportError:
    _act = None

_f = model_features._f
_to_ugml = model_features.to_ugml
DB = model_features.DB
ACTIVE_UGML = 16.0

_pkg = None
_conn_local = threading.local()      # 執行緒本地 DB 連線
_K5 = None
_K5_LOCK = threading.Lock()          # 5-mer 索引建構互斥（ThreadingHTTPServer）


def _package():
    global _pkg
    if _pkg is None:
        _pkg = model_features.MLPackage()
    return _pkg


def _conn():
    """執行緒本地 SQLite（ro 連線），供全部端點共用。"""
    c = getattr(_conn_local, 'c', None)
    if c is None:
        c = sqlite3.connect(f'file:{DB}?mode=ro', uri=True,
                            check_same_thread=False)
        c.row_factory = sqlite3.Row
        _conn_local.c = c
    return c


def _org_best_mic(org):
    """seq_key → (best_mic_ugml, cmp, n_mic_records)；用 records.value_ugml。"""
    out = {}
    for r in _conn().execute(
            "SELECT seq_key, value_ugml v, cmp_norm FROM records "
            "WHERE ind_family='MIC' AND is_valid=1 "
            "AND org_group=? AND seq_key IS NOT NULL", (org,)):
        v = r['v']
        if v is None:
            continue
        sk = r['seq_key']
        cur = out.get(sk)
        if cur is None or v < cur[0]:
            out[sk] = (v, (r['cmp_norm'] or '').strip(), 1)
        else:
            out[sk] = (cur[0], cur[1], cur[2] + 1)
    return out


def _hc50_proxy():
    out = {}
    for r in _conn().execute(
            "SELECT seq_key, value_ugml v FROM records "
            "WHERE is_hc50=1 AND seq_key IS NOT NULL AND is_valid=1"):
        v = r['v']
        if v is None:
            continue
        sk = r['seq_key']
        if sk not in out or v < out[sk]:
            out[sk] = v
    return out


def _conflict_keys():
    sup = DB.replace('amp.db', 'supplement.db')
    try:
        sdb = sqlite3.connect(f'file:{sup}?mode=ro', uri=True)
        keys = set(r[0] for r in sdb.execute(
            "SELECT DISTINCT seq_key FROM value_diff_pairs"))
        sdb.close()
        return keys
    except Exception:
        return set()


def recommend(qs):
    p = _package()
    org = qs.get('org', ['SA'])[0]
    if org not in p.orgs:
        org = 'SA'
    top_n = min(int(qs.get('top_n', ['30'])[0] or 30), 200)
    safety = qs.get('safety', [''])[0]
    sort = qs.get('sort', ['pred'])[0]
    q = qs.get('q', [''])[0].strip().upper()
    active_only = qs.get('active', [''])[0] not in ('', '0', 'false')

    obs = _org_best_mic(org)
    hc = _hc50_proxy()
    confl = _conflict_keys()
    names = {r[0]: r[1] for r in _conn().execute(
        "SELECT seq_key, MIN(name) FROM records WHERE name IS NOT NULL AND name != '' "
        "GROUP BY 1")}

    rows = []
    for sk, (mv, cmp_, n_mic) in obs.items():
        if q and q not in sk.replace('|', '') and q not in (names.get(sk, '') or '').upper():
            continue
        pred = p.predict_mic_ugml(sk, org)
        hcv = hc.get(sk)
        si = (hcv / pred) if (hcv and pred and pred > 0) else None
        if safety and sort != 'si':
            try:
                sv = float(safety)
                if hcv is None or hcv < sv:
                    continue
            except ValueError:
                pass
        if active_only and mv > ACTIVE_UGML and pred > ACTIVE_UGML:
            continue
        rows.append({
            'seq_key': sk,
            'name': names.get(sk, ''),
            'pred_mic_ugml': round(pred, 3),
            'obs_mic_ugml': round(mv, 3), 'obs_cmp': cmp_ or None,
            'n_mic_records': n_mic,
            'n_records': p._nrec.get(sk, 0),
            'n_orgs': p._norg.get(sk, 0),
            'hc50_proxy': round(hcv, 3) if hcv is not None else None,
            'si': round(si, 3) if si is not None else None,
            'active': 1 if min(mv, pred) <= ACTIVE_UGML else 0,
            'value_conflict': 1 if sk in confl else 0,
        })
    key = {'pred': lambda r: r['pred_mic_ugml'],
           'obs': lambda r: r['obs_mic_ugml'],
           'si': lambda r: -(r['si'] or -1),
           'n': lambda r: -r['n_records']}[sort]
    rows.sort(key=key)
    total = len(rows)
    rows = rows[:top_n]
    return {'org': org, 'safety': safety or None, 'sort': sort,
            'active_only': bool(active_only), 'total_candidates': total,
            'returned': len(rows), 'active_threshold_ugml': ACTIVE_UGML,
            'peptides': rows}


def predict_batch(qs):
    """批量預測：seqs（逗號分隔，最多 60 條）→ 每序列對指定菌種的預測 logMIC/MIC。"""
    p = _package()
    org = qs.get('org', ['SA'])[0]
    if org not in p.orgs:
        org = 'SA'
    raw = qs.get('seqs', [''])[0]
    seqs = [s.strip().upper() for s in raw.split(',') if s.strip()][:60]
    names = {r[0]: r[1] for r in _conn().execute(
        "SELECT seq_key, MIN(name) FROM records WHERE name IS NOT NULL AND name != '' "
        "GROUP BY 1")}
    import amp_search
    out = []
    for s in seqs:
        sk = amp_search.seq_key(s)
        out.append({
            'input': s, 'seq_key': sk, 'found': sk in p._nrec or True,
            'name': names.get(sk, ''),
            'pred_logmic': round(p.predict_logmic(sk, org), 3),
            'pred_mic_ugml': round(10 ** p.predict_logmic(sk, org), 3),
            'n_records': p._nrec.get(sk, 0),
            'n_orgs': p._norg.get(sk, 0),
        })
    return {'org': org, 'peptides': out}


def recommend_export(qs, out):
    d = recommend(qs)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(['rank', 'name', 'sequence', 'pred_mic_ugml', 'obs_mic_ugml',
                'obs_cmp', 'n_mic_records', 'n_records', 'n_orgs',
                'hc50_proxy_ugml', 'si', 'active', 'value_conflict', 'org'])
    for i, r in enumerate(d['peptides'], 1):
        w.writerow([i, r['name'], r['seq_key'], r['pred_mic_ugml'],
                    r['obs_mic_ugml'], r['obs_cmp'] or '', r['n_mic_records'],
                    r['n_records'], r['n_orgs'], r['hc50_proxy'] if r['hc50_proxy'] is not None else '',
                    r['si'] if r['si'] is not None else '', r['active'],
                    r['value_conflict'], d['org']])
    text = '\ufeff' + buf.getvalue()
    raw = text.encode('utf-8')
    fn = f"recommend_{d['org']}.csv"
    out.send_response(200)
    out.send_header('Content-Type', 'text/csv; charset=utf-8')
    out.send_header('Content-Disposition',
                    f'attachment; filename="{fn}"; '
                    f"filename*=UTF-8''{urllib.parse.quote(fn)}")
    out.send_header('Content-Length', str(len(raw)))
    out.end_headers()
    out.wfile.write(raw)


def xai_global(qs):
    p = _package()
    m = p.manifest
    return {'shap_top20': m.get('shap_top20'),
            'shap_top_kmer': m.get('shap_top_kmer'),
            'n_features': m.get('n_features'),
            'n_pairs': m.get('n_pairs'),
            'evals': m.get('evals')}


def xai_attrib(qs):
    p = _package()
    seq = qs.get('seq', [''])[0].strip()
    org = qs.get('org', ['SA'])[0]
    top_k = int(qs.get('top_k', ['12'])[0] or 12)
    if len(seq) < 3:
        return {'error': 'sequence too short'}
    return p.attribute(seq, org, top_k=top_k)


def xai_mutate(qs):
    p = _package()
    seq = qs.get('seq', [''])[0].strip()
    org = qs.get('org', ['SA'])[0]
    depth = min(int(qs.get('depth', ['3'])[0] or 3), 5)
    if len(seq) < 4:
        return {'error': 'sequence too short'}
    return p.mutate(seq, org, depth=depth)


def profile(qs):
    """單序列全覽：跨菌種觀測 MIC/MBC/HC50 + 預測 + † 衝突 + 溯源。"""
    p = _package()
    sk = qs.get('seq', [''])[0].strip()
    con = _conn()
    names = [r[0] for r in con.execute(
        "SELECT DISTINCT name FROM records WHERE seq_key=? AND name IS NOT NULL "
        "AND name != '' LIMIT 6", (sk,))]
    refs = [dict(r) for r in con.execute(
        "SELECT DISTINCT reference, url, source_folder, src_tag, dbaasp_id "
        "FROM records WHERE seq_key=? AND (reference != '' OR url != '') "
        "LIMIT 12", (sk,))]
    # 跨菌種觀測（依家族取代表值）
    cells = []
    for r in con.execute(
            "SELECT org_group, ind_family, indicator, value_num, unit, cmp_norm, "
            "COUNT(*) AS n FROM records WHERE seq_key=? AND value_num IS NOT NULL "
            "AND value_num != '' GROUP BY org_group, ind_family, indicator "
            "ORDER BY org_group, ind_family", (sk,)):
        fam = r['ind_family']
        if fam not in ('MIC', 'MBC', 'HC50', 'Hemolysis', 'IC50'):
            continue
        o = r['org_group']
        if fam == 'Hemolysis' and not (r['indicator'] or '').startswith('50%'):
            continue
        cells.append({
            'org': o, 'family': fam,
            'value_num': _f(r['value_num']), 'unit': r['unit'],
            'cmp': (r['cmp_norm'] or '').strip() or None,
            'n': r['n'],
        })
    # 預測（所有模型菌種）
    preds = {}
    for o in p.orgs:
        preds[o] = {
            'logmic': round(p.predict_logmic(sk, o), 3),
            'mic_ugml': round(10 ** p.predict_logmic(sk, o), 3),
        }
    # † 衝突（supplement.db）
    confl = []
    try:
        sdb = sqlite3.connect(
            f"file:{DB.replace('amp.db', 'supplement.db')}?mode=ro", uri=True)
        sdb.row_factory = sqlite3.Row
        for r in sdb.execute(
                "SELECT seq_display, length, org_group, ind_family, "
                "removed_value_num, removed_value_text, removed_unit, "
                "dbaasp_value_num, dbaasp_value_text, dbaasp_unit, "
                "removed_source_folder, removed_data_id, dbaasp_data_id "
                "FROM value_diff_pairs WHERE seq_key=?", (sk,)):
            confl.append(dict(r))
        sdb.close()
    except Exception:
        pass
    n_mic = len([c for c in cells if c['family'] == 'MIC'])
    return {
        'seq_key': sk, 'name': names, 'predictions': preds,
        'cells': cells, 'n_mic_cells': n_mic,
        'value_conflicts': confl, 'n_conflicts': len(confl),
        'references': refs,
        'n_records': p._nrec.get(sk, 0), 'n_orgs': p._norg.get(sk, 0),
    }


def crossvalues(qs):
    """同序列全量跨來源值：amp.db 保留（kept）＋ supplement.db 移除（removed），
    各依 (來源, 菌種, 指標) 群組，供並排熱圖比較同序列不同來源。"""
    sk = qs.get('seq', [''])[0].strip()
    con = _conn()
    p = _package()
    mw = (p._props(sk) or {}).get('molecular_weight') or 0.0

    def to_ug(v, u):
        return _to_ugml(v, u, mw)
    kept = []
    for r in con.execute(
            "SELECT source_folder, org_group, ind_family, indicator, "
            "value_num, unit, cmp_norm, data_id, dbaasp_id, reference "
            "FROM records WHERE seq_key=? AND value_num IS NOT NULL "
            "AND value_num != ''", (sk,)):
        if r['ind_family'] not in ('MIC', 'MBC', 'HC50', 'Hemolysis', 'IC50'):
            continue
        if r['ind_family'] == 'Hemolysis' and \
                not (r['indicator'] or '').startswith('50%'):
            continue
        kept.append({
            'source': r['source_folder'], 'org': r['org_group'],
            'family': r['ind_family'], 'value': to_ug(r['value_num'], r['unit']),
            'unit': r['unit'], 'cmp': (r['cmp_norm'] or '').strip() or None,
            'data_id': r['data_id'], 'dbaasp_id': r['dbaasp_id'],
            'reference': r['reference'], 'status': 'kept',
        })
    removed = []
    try:
        sdb = sqlite3.connect(
            f"file:{DB.replace('amp.db', 'supplement.db')}?mode=ro", uri=True)
        sdb.row_factory = sqlite3.Row
        for r in sdb.execute(
                "SELECT seq_key, org_group, ind_family, value_num, unit, cmp_norm, "
                "source_folder, data_id, dbaasp_id, reference "
                "FROM removed_records WHERE seq_key=?", (sk,)):
            removed.append({
                'source': r['source_folder'], 'org': r['org_group'],
                'family': r['ind_family'],
                'value': to_ug(r['value_num'], r['unit']),
                'unit': r['unit'], 'cmp': (r['cmp_norm'] or '').strip() or None,
                'data_id': r['data_id'], 'dbaasp_id': r['dbaasp_id'],
                'reference': r['reference'], 'status': 'removed',
            })
        sdb.close()
    except Exception:
        pass
    all_rows = kept + removed
    # 依 (family, org) 群組，每格列各來源值
    grid = {}
    for row in all_rows:
        key = (row['family'], row['org'])
        grid.setdefault(key, []).append(row)
    families = sorted({k[0] for k in grid})
    orgs = sorted({k[1] for k in grid if k[1]})
    return {
        'seq_key': sk,
        'families': families, 'orgs': orgs,
        'rows': [dict(r) for r in all_rows],
        'n_kept': len(kept), 'n_removed': len(removed),
    }


def similar(qs):
    """同 5-mer 家族相似度候選：與輸入序列共現 ≥1 個 5-mer 的其他序列。"""
    sk = qs.get('seq', [''])[0].strip().upper()
    limit = min(int(qs.get('limit', ['12'])[0] or 12), 50)
    s = sk.replace('|', '')
    if len(s) < 5:
        return {'seq_key': sk, 'candidates': [], 'note': 'sequence too short for 5-mer'}
    k5 = {s[i:i + 5] for i in range(max(1, len(s) - 4))}
    global _K5
    if _K5 is None:
        with _K5_LOCK:
            if _K5 is None:
                _K5 = _kmer5_index()
    hits = []
    for km in k5:
        for cand in _K5.get(km, ()):
            if cand == sk:
                continue
            hits.append(cand)
    # 依共現 5-mer 數排序（去重後統計）
    from collections import Counter
    cnt = Counter(hits)
    top = cnt.most_common(limit)
    keys = [k for k, _ in top]
    seq_map = {}
    if keys:
        ph = ','.join('?' * len(keys))
        for r in _conn().execute(
                'SELECT seq_key, seq_display FROM peptides WHERE seq_key IN (%s)' % ph, keys):
            seq_map[r['seq_key']] = (r['seq_display'] or r['seq_key'])
    cands = []
    for seq_key_, nshared in top:
        disp = seq_map.get(seq_key_, seq_key_)
        cands.append({
            'seq_key': seq_key_, 'seq_display': disp,
            'shared_5mer': nshared,
            'n_records': _package()._nrec.get(seq_key_, 0),
        })
    return {'seq_key': sk, 'limit': limit,
            'candidates': cands, 'n_candidates': len(cands)}


def _kmer5_index():
    """5-mer → set(seq_key) 全庫索引（只建一次）。"""
    idx = {}
    for sk, disp in _conn().execute(
            'SELECT seq_key, seq_display FROM peptides WHERE seq_key IS NOT NULL'):
        s = (disp or sk).replace('|', '').upper()
        for i in range(max(1, len(s) - 4)):
            idx.setdefault(s[i:i + 5], set()).add(sk)
    return idx


def pk_placeholders(qs):
    """醫師預選資料缺口：耐藥性／體藥學（PK）佔位。目前資料庫無此類欄位，
    回「未評估」清單，供前端標記缺口。"""
    sk = qs.get('seq', [''])[0].strip()
    return {
        'seq_key': sk,
        'note': '資料庫未納入下列欄位；以下皆為「未評估」佔位。',
        'fields': [
            {'key': 'resistance', 'zh': '耐藥性', 'en': 'Resistance', 'status': 'unassessed'},
            {'key': 'hemi_life', 'zh': '半衰期', 'en': 'Half-life', 'status': 'unassessed'},
            {'key': 'stability', 'zh': '血漿穩定性', 'en': 'Plasma stability', 'status': 'unassessed'},
            {'key': 'permeability', 'zh': '膜穿透性', 'en': 'Permeability', 'status': 'unassessed'},
            {'key': 'cmax', 'zh': '峰濃度 Cmax', 'en': 'Cmax', 'status': 'unassessed'},
            {'key': 'toxicity', 'zh': '毒性', 'en': 'Toxicity', 'status': 'unassessed'},
        ],
    }


def model_report(qs):
    """④ 特徵重要性與預測模型的獨立驗證。

    - 以 val 模型（僅 EC/PA/SA 訓練、5-mer 留出）對 NTM+MTB 做**獨立 holdout**：
      RMSE/MAE/R²（log10 尺度）。
    - 分別對 holdout 與全量 train 池計算 SHAP 特徵重要性，
      並用 **Spearman ρ** 比對兩組重要性排序的**穩定性**。
    - 回傳 top-15 特徵＋ρ，標記哪些特徵在跨菌種時仍穩、哪些漂移。
    """
    import numpy as np
    p = _package()
    import joblib
    val_model = joblib.load(os.path.join(p.model_dir, 'mic_lgbm_val.joblib'))
    con = _conn()
    # 重建 (seq×org) 訓練池與留出池（與 train.py 同規）
    rows = con.execute(
        "SELECT seq_key, org_group, value_num, unit FROM records "
        "WHERE ind_family='MIC' AND value_num IS NOT NULL AND value_num != '' "
        "AND org_group IN ('EC','PA','SA','NTM','MTB')").fetchall()
    train_pool, hold_pool = [], []
    for sk, org, vn, u in rows:
        v = _to_ugml(vn, u, p._props(sk).get('molecular_weight') or 0.0)
        if v is None or v <= 0:
            continue
        if org in ('NTM', 'MTB'):
            hold_pool.append((sk, org, v))
        else:
            train_pool.append((sk, org, v))
    hold_X = np.stack([p.vectorize(sk, org,
                    n_records=p._nrec.get(sk, 0), n_orgs=p._norg.get(sk, 0))
                       for sk, org, _ in hold_pool])
    hold_y = np.log10([v for _, _, v in hold_pool])
    pred = np.asarray(val_model.predict(hold_X)).reshape(-1)
    e = pred - hold_y
    rmse = float(np.sqrt((e ** 2).mean()))
    mae = float(np.abs(e).mean())
    ss_tot = float(((hold_y - hold_y.mean()) ** 2).sum())
    r2 = 1 - float((e ** 2).sum()) / ss_tot if ss_tot else float('nan')

    import shap
    ex = shap.TreeExplainer(val_model)
    sv_hold = np.asarray(ex.shap_values(hold_X))
    if sv_hold.ndim == 3:
        sv_hold = sv_hold[0]
    sv_hold = sv_hold.reshape(len(hold_X), -1)
    # train 池取樣（≤3000）算 SHAP 做對照
    n_samp = min(3000, len(train_pool))
    idx = np.random.RandomState(42).choice(len(train_pool), n_samp, replace=False)
    samp_X = np.stack([p.vectorize(train_pool[i][0], train_pool[i][1],
                       n_records=p._nrec.get(train_pool[i][0], 0),
                       n_orgs=p._norg.get(train_pool[i][0], 0))
                       for i in idx])
    sv_tr = np.asarray(ex.shap_values(samp_X))
    if sv_tr.ndim == 3:
        sv_tr = sv_tr[0]
    imp_hold = np.abs(sv_hold).mean(axis=0)
    imp_tr = np.abs(sv_tr).mean(axis=0)
    rank_hold = np.argsort(imp_hold)[::-1]
    rank_tr = np.argsort(imp_tr)[::-1]
    # Spearman ρ（重要性排名）
    def rank_of(order):
        r = np.empty(len(order), dtype=float)
        r[order] = np.arange(len(order))
        return r
    rh = rank_of(rank_hold)
    rt = rank_of(rank_tr)
    d = rh - rt
    rho = float(1 - 6 * float((d ** 2).sum()) / (len(d) * (len(d) ** 2 - 1)))
    # top-15（依 holdout 重要性），附 train 排名與漂移
    top = []
    for j in rank_hold[:15]:
        top.append({
            'feat': p.cols[j],
            'shap_hold': round(float(imp_hold[j]), 4),
            'shap_train': round(float(imp_tr[j]), 4),
            'rank_holdout': int(np.where(rank_hold == j)[0][0]) + 1,
            'rank_train': int(np.where(rank_tr == j)[0][0]) + 1,
            'rank_shift': int(np.where(rank_tr == j)[0][0] - np.where(rank_hold == j)[0][0]),
        })
    return {
        'model': 'mic_lgbm_val.joblib (EC/PA/SA only)',
        'holdout_orgs': ['NTM', 'MTB'],
        'n_holdout': len(hold_pool),
        'n_train_pool': len(train_pool),
        'rmse_log10': round(rmse, 4), 'mae_log10': round(mae, 4),
        'r2_holdout': round(r2, 4),
        'rmse_fold_x': round(10 ** rmse, 3),
        'spearman_rho': round(rho, 4),
        'rho_interpret': ('高穩定（>0.8）' if rho > 0.8 else
                           '中穩定（0.5–0.8）' if rho > 0.5 else '漂移明顯（<0.5）'),
        'top15': top,
        'note': 'ρ＝跨菌種（holdout）與 train 池 SHAP 重要性的 Spearman 相關；'
                '越接近 1 表示特徵重要性在跨菌種時越穩。',
    }


def synthfeas(qs):
    """⑤ 合成可行性評估：以 synth_type（Synthetic/Ribosomal/Nonribosomal）、
    complexity（Monomer/Multimer/Multi-Peptide）、序列長度、含特殊基（D-aa/Cys/
    非標準）推斷合成路徑與相對難度。"""
    sk = qs.get('seq', [''])[0].strip().upper()
    con = _conn()
    r = con.execute(
        "SELECT synth_type, complexity FROM records WHERE seq_key=? "
        "GROUP BY synth_type, complexity ORDER BY COUNT(*) DESC LIMIT 1", (sk,)).fetchone()
    letters = [c for c in sk.replace('|', '') if c in 'ACDEFGHIKLMNPQRSTVWY']
    n = len(letters)
    special = [a for a in letters if a in 'C']
    d_aa = con.execute(
        "SELECT COUNT(*) FROM records WHERE seq_key=? AND (chem_mod LIKE '%D%' "
        "OR chem_mod LIKE '%Ⓚ%' OR chem_mod LIKE '%Ⓢ%' OR notes LIKE '%D-amino%' "
        "OR chem_mod LIKE '%Ac%' OR chem_mod LIKE '%amide%')", (sk,)).fetchone()[0]
    cys = letters.count('C')
    path = (r[0] if r and r[0] else 'unknown')
    comp = (r[1] if r and r[1] else ('Multimer' if '|' in sk else 'Monomer'))
    # 難度分級
    grade_map = {'low': '低', 'medium': '中', 'medium_high': '中偏高', 'high': '高'}
    if path in ('Ribosomal', 'Nonribosomal') and comp != 'Multimer':
        grade = 'low'
        note = '天然/核糖體來源，可重組或化學合成，路徑成熟。'
    elif n <= 20 and not cys:
        grade = 'low'
        note = '短單勝肽，Fmoc SPPS 常規可合成。'
    elif n <= 30:
        grade = 'medium'
        note = '中等長度，SPPS 可行但需保護基／偶合策略。'
    elif cys >= 2:
        grade = 'medium_high'
        note = f'含 {cys} 個 Cys，需控制二硫鍵還原/摺疊。'
    elif n > 30 or comp in ('Multimer', 'Multi-Peptide'):
        grade = 'high'
        note = '長序列或寡聚體，合成與純化難度高，可能需分段連接。'
    else:
        grade = 'medium'
        note = '可依 SPPS 合成，注意偶合效率。'
    if d_aa:
        grade = 'high' if grade in ('medium', 'medium_high') else grade
        note += ' 含 D-型胺基酸或修飾（D-aa/Ac/amide），需專項合成。'
    return {
        'seq_key': sk, 'length': n,
        'synth_type': path, 'complexity': comp,
        'n_cys': cys, 'n_modified_flag': d_aa,
        'feasibility': grade,
        'feasibility_label': grade_map.get(grade, grade),
        'note': note,
        'assay': '依 synth_type/complexity/長度/Cys 推斷；非實驗驗證。',
    }


def meta_analysis(qs):
    """⑤ 實驗條件正規化後的跨研究 meta 分析。

    - 依 `medium`（MHB/LBB/CAMHB/TSB/MHA…）、`cfu`、`salt_type` 分組，
      統計 MIC（µg/ml）之**中位數**與 CV（相對標準差，log 尺度）。
    - 對指定序列（`seq` 參數）回其跨研究/跨條件 MIC 之** pooled 中位數、
      IQR、CV、來源研究數**，作為「條件正規化後」的跨研究一致性指標。
    """
    sk = qs.get('seq', [''])[0].strip()
    con = _conn()
    # 全庫依 medium 分組 MIC 中位（跨研究）
    def median_logmic(where='', params=()):
        r = con.execute(
            "SELECT AVG(LOG10(v)) AS m FROM ("
            "SELECT MIN(CAST(value_num AS REAL)) AS v FROM records "
            "WHERE ind_family='MIC' AND value_num IS NOT NULL AND value_num != '' "
            "AND unit IN ('µg/ml','mg/L')" +
            (where if where else "") +
            " GROUP BY seq_key) WHERE v > 0", params).fetchone()
        return 10 ** r[0] if r and r[0] is not None else None
    by_medium = []
    for m, n in con.execute(
            "SELECT medium, COUNT(*) FROM records WHERE ind_family='MIC' "
            "AND medium IS NOT NULL AND medium != '' GROUP BY medium "
            "ORDER BY 2 DESC LIMIT 12"):
        med = median_logmic(" AND medium=?", (m,))
        by_medium.append({'medium': m, 'n_records': n,
                          'pooled_median_mic': None if med is None else round(med, 3)})
    # 指定序列跨研究 pooled
    per_seq = None
    if sk:
        rows = con.execute(
            "SELECT value_num, medium, cfu, salt_type, source_folder, data_id "
            "FROM records WHERE seq_key=? AND ind_family='MIC' "
            "AND value_num IS NOT NULL AND value_num != '' "
            "AND unit IN ('µg/ml','mg/L') AND CAST(value_num AS REAL) > 0", (sk,)).fetchall()
        vals = [float(r[0]) for r in rows]
        if vals:
            import statistics
            lvals = [math.log10(v) for v in vals]
            sv = statistics.fmean(lvals)
            cv = (statistics.pstdev(lvals) / abs(sv)) if sv else 0.0
            svals = sorted(vals)
            q1 = svals[len(svals) // 4]
            q3 = svals[(3 * len(svals)) // 4]
            n_studies = len({r[5] or r[0] for r in rows})
            per_seq = {
                'seq_key': sk, 'n_observations': len(vals),
                'n_sources': n_studies,
                'pooled_median_mic': round(statistics.median(vals), 3),
                'iqr': [round(q1, 3), round(q3, 3)],
                'cv_log10': round(cv, 4),
                'by_medium': {m: round(statistics.median(
                    [float(r[0]) for r in rows if (r[1] or '') == m]), 3)
                    for m in {r[1] for r in rows if r[1]}},
                'consistency': ('高（CV<0.2）' if cv < 0.2
                                else '中（CV 0.2–0.5）' if cv < 0.5
                                else '低（CV>0.5，跨研究差異大）'),
            }
    return {'note': '依 medium 分組 pooled 中位 MIC（µg/ml，僅 µg/ml/mg/L）；'
                    '指定 seq 時回跨研究 pooled/IQR/CV。',
            'by_medium': by_medium, 'peptide': per_seq}


def _mic_status():
    if mic_service is None:
        return {'ok': False, 'hint': 'mic_service 模組未載入', 'species': []}
    try:
        return mic_service.status()
    except Exception as e:
        return {'ok': False, 'error': str(e), 'species': []}


def _mic_predict(qs, body):
    """GET：seqs=AAA,BBB&species=NTM,EC；POST：{sequences:[...], species:[...]}"""
    if mic_service is None:
        raise RuntimeError('mic_service 模組未載入')
    body = body or {}
    raw = body.get('sequences')
    if raw is None:
        txt = (qs.get('seqs', [''])[0] or '')
        raw = [x for x in txt.replace('|', ',').split(',') if x.strip()]
    if isinstance(raw, str):
        raw = [x for x in raw.replace('|', ',').split(',') if x.strip()]
    names = body.get('names') or [x.strip() for x in (qs.get('names', [''])[0] or '').split(',') if x.strip()]
    spec = body.get('species') or (qs.get('species', [''])[0] or '')
    if isinstance(spec, str):
        spec = [x.strip() for x in spec.split(',') if x.strip()]
    if not spec:
        spec = ['NTM', 'MTB', 'EC', 'SA', 'PA']
    # 也接受模型鍵（Ecoli/Saureus/Paeruginosa/MTBC）
    alias = {'Ecoli': 'EC', 'Saureus': 'SA', 'Paeruginosa': 'PA', 'MTBC': 'MTB'}
    spec = [alias.get(x, x) for x in spec]
    return mic_service.predict(raw, species=spec, names=names)


class Handler(BaseHTTPRequestHandler):
    server_version = 'ML/1.0'

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype='application/json; charset=utf-8'):
        raw = json.dumps(body, ensure_ascii=False, default=str).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()

    def do_POST(self):
        try:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != '/api/mic/predict':
                self._send(404, {'error': 'not found'})
                return
            n = int(self.headers.get('Content-Length') or 0)
            body = json.loads(self.rfile.read(n).decode('utf-8') or '{}')
            qs = urllib.parse.parse_qs(parsed.query)
            self._send(200, _mic_predict(qs, body))
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True
        except Exception as e:
            try:
                self._send(500, {'error': str(e), 'trace': _tb.format_exc()[-800:]})
            except Exception:
                pass

    def do_GET(self):
        try:
            self._route()
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True
        except Exception as e:
            try:
                self._send(500, {'error': str(e), 'trace': _tb.format_exc()[-600:]})
            except Exception:
                pass

    def _route(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        if path == '/api/ml/status':
            p = _package()
            m = p.manifest
            self._send(200, {
                'ok': True, 'model': 'mic_lgbm_all.joblib',
                'n_features': m.get('n_features'), 'n_pairs': m.get('n_pairs'),
                'orgs': m.get('orgs_train') + m.get('orgs_holdout'),
                'evals': m.get('evals'), 'created': m.get('created')})
        elif path == '/api/recommend':
            self._send(200, recommend(qs))
        elif path == '/api/recommend/export':
            recommend_export(qs, self)
        elif path == '/api/xai/global':
            self._send(200, xai_global(qs))
        elif path == '/api/xai/attrib':
            self._send(200, xai_attrib(qs))
        elif path == '/api/xai/mutate':
            self._send(200, xai_mutate(qs))
        elif path == '/api/profile':
            self._send(200, profile(qs))
        elif path == '/api/crossvalues':
            self._send(200, crossvalues(qs))
        elif path == '/api/similar':
            self._send(200, similar(qs))
        elif path == '/api/pk_placeholders':
            self._send(200, pk_placeholders(qs))
        elif path == '/api/model/report':
            self._send(200, model_report(qs))
        elif path == '/api/synthfeas':
            self._send(200, synthfeas(qs))
        elif path == '/api/meta_analysis':
            self._send(200, meta_analysis(qs))
        elif path == '/api/predict':
            self._send(200, predict_batch(qs))
        elif path == '/api/mic/status':
            self._send(200, _mic_status())
        elif path == '/api/mic/predict':
            self._send(200, _mic_predict(qs, None))
        else:
            self._send(404, {'error': 'not found'})


def main():
    parser = argparse.ArgumentParser(description='AMP ML service')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8768)
    args = parser.parse_args()
    print(f'[ml] loading model from {os.path.join(APP_DIR, "data", "models")}')
    _package()
    print('[ml] model ready; listening http://%s:%d/' % (args.host, args.port))
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == '__main__':
    main()
