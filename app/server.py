# -*- coding: utf-8 -*-
"""
MIC BioActivity Intelligence — 本地 HTTP 伺服器（完整端點版）
------------------------------------------------------------------
純 Python 標準函式庫；資料庫以唯讀方式開啟。
  * 前端靜態檔：app/static/（index.html / app.js / i18n.js / style.css）
  * 查詢核心：amp_search.py（序列/編號/名稱/近似），理化性質：peptide_props.py
  * 補充資料：data/supplement.db（DBASSP 為主去重時被移除的紀錄）

啟動：python app/server.py [--host 127.0.0.1] [--port 8766]
"""
import os
import sys
import json
import time
import math
import csv
import io
import re
import argparse
import sqlite3
import threading
import urllib.parse
import traceback as _tb
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

DB_PATH = os.path.join(HERE, 'data', 'amp.db')
SUPP_PATH = os.path.join(HERE, 'data', 'supplement.db')
STATIC_DIR = os.path.join(HERE, 'static')


def _read_version():
    """版本號唯一來源：deploy/version.txt（EXE 內為 app/version.txt）。

    兩者都不在時回空字串，前端維持寫死的徽章。
    """
    for rel in (('..', 'deploy', 'version.txt'), ('version.txt',)):
        try:
            with open(os.path.join(HERE, *rel), encoding='utf-8') as f:
                v = f.read().strip()
        except OSError:
            continue
        if v:
            return v
    return ''


VERSION = _read_version()
# HC50 曲線挖掘產物（唯讀 JSON；由 ACP_HC50_CURVE_MINING 產生，缺檔時前端自動隱藏）
HC50_NUANCE_PATH = os.path.join(os.path.dirname(HERE), 'ACP_HC50_CURVE_MINING',
                                'output', '08_final_dataset', 'hc50_web_nuances.json')

ORG_ORDER = ['EC', 'PA', 'SA', 'NTM', 'MTB', 'HC']

# ── 安全網：Windows pipe 斷開時 stdout/stderr 崩潰 ───────────────
class _SafeStream:
    def __init__(self, inner=None):
        self._inner = inner
    def write(self, s):
        if self._inner:
            try: self._inner.write(s)
            except Exception: pass
        return len(s)
    def flush(self):
        if self._inner:
            try: self._inner.flush()
            except Exception: pass
    def fileno(self):
        try: return self._inner.fileno()
        except Exception: return -1
    def isatty(self): return False
    def readable(self): return False
    def writable(self): return True
    def seekable(self): return False

sys.stdout = _SafeStream(sys.__stdout__ if hasattr(sys, '__stdout__') else None)
sys.stderr = _SafeStream(sys.__stderr__ if hasattr(sys, '__stderr__') else None)
import http.server as _http_server
_http_server.SYS_STDOUT = sys.stdout

_CRASH_LOG = os.path.join(HERE, 'server_crash.log')
def _crash_writer(et, ev, tb):
    try:
        with open(_CRASH_LOG, 'a', encoding='utf-8') as f:
            f.write(f"[{threading.current_thread().name}] {et.__name__}: {ev}\n")
            f.write(''.join(_tb.format_tb(tb)))
    except Exception:
        pass
threading.excepthook = lambda et, ev, tb: _crash_writer(et, ev, tb)
sys.excepthook = lambda et, ev, tb: _crash_writer(et, ev, tb)

def _safe_print(*a, **kw):
    try: print(*a, **kw)
    except Exception: pass

import amp_search
import peptide_props
import activity

# ── 查詢引擎與連線 ───────────────────────────────────────────────
_local = threading.local()

def _db():
    c = getattr(_local, 'db', None)
    if c is None:
        c = sqlite3.connect(f'file:{DB_PATH}?mode=ro', uri=True, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA query_only=ON')
        _local.db = c
    return c

def _q(sql, params=()):
    return [dict(r) for r in _db().execute(sql, params)]

def _q1(sql, params=()):
    r = _db().execute(sql, params).fetchone()
    return dict(r) if r else None

_HC50_NUANCE = None
_HC50_NUANCE_TS = 0.0


def _hc50_nuance():
    """非正式 HC50 註記表（seq_key → {verdict, grade, hc50, reason, spark…}）。

    檔案不存在＝完全回到舊行為（前端不顯示任何標記）。
    """
    global _HC50_NUANCE, _HC50_NUANCE_TS
    try:
        ts = os.path.getmtime(HC50_NUANCE_PATH)
    except OSError:
        return {'available': False, 'web': {}}
    if _HC50_NUANCE is not None and ts == _HC50_NUANCE_TS:
        return _HC50_NUANCE
    try:
        with open(HC50_NUANCE_PATH, encoding='utf-8') as f:
            d = json.load(f)
        d['available'] = True
    except Exception:
        return {'available': False, 'web': {}}
    _HC50_NUANCE, _HC50_NUANCE_TS = d, ts
    return d


_HC50_SRC_CACHE = None


def _hc50_src_map():
    """seq_key → 正式／非正式 HC50 最佳值（µg/ml）。

    正式：comparison 為 '='（或空）且家族為 HC50（DRAMP）或 Hemolysis；
    非正式：is_hc50=1 但比較符為 '>'、'<'、'>>'…（邊界值，如「>66 µg/ml 才達 50%」），
            語意是「HC50 > 66」，不能當成實測 HC50。原資料與 is_hc50 不動，只加標示。
    """
    global _HC50_SRC_CACHE
    if _HC50_SRC_CACHE is not None:
        return _HC50_SRC_CACHE
    m = {}
    try:
        for r in _db().execute(
                "SELECT seq_key, ind_family, cmp_norm, value_ugml FROM records "
                "WHERE is_hc50=1 AND is_valid=1 AND seq_key IS NOT NULL "
                "AND value_ugml IS NOT NULL"):
            sk = r['seq_key']
            cm = (r['cmp_norm'] or '').strip()
            formal = cm in ('', '=') and r['ind_family'] in ('HC50', 'Hemolysis')
            d = m.setdefault(sk, {'formal': None, 'nonformal': None,
                                  'n_formal': 0, 'n_nonformal': 0})
            k = 'formal' if formal else 'nonformal'
            d['n_' + k] += 1
            v = r['value_ugml']
            if d[k] is None or v < d[k]:
                d[k] = v
    except Exception:
        pass
    _HC50_SRC_CACHE = m
    return m


def hc50_source(sk, v=None):
    """回傳 'formal' | 'nonformal' | 'both' | ''（空＝無從得知）。"""
    d = _hc50_src_map().get(sk)
    if not d:
        return ''
    f, nf = d['formal'], d['nonformal']
    if v is None:
        v = min(x for x in (f, nf) if x is not None) if (f is not None or nf is not None) else None
        if v is None:
            return ''
    ff = f is not None and abs(f - v) < 1e-6
    nn = nf is not None and abs(nf - v) < 1e-6
    if ff and nn:
        return 'both'
    if ff:
        return 'formal'
    if nn:
        return 'nonformal'
    if f is not None and nf is not None:
        return 'formal' if abs(f - v) <= abs(nf - v) else 'nonformal'
    return 'formal' if f is not None else 'nonformal'


def _supp_db():
    if not os.path.exists(SUPP_PATH):
        return None
    c = getattr(_local, 'supp', None)
    if c is None:
        c = sqlite3.connect(f'file:{SUPP_PATH}?mode=ro', uri=True, check_same_thread=False)
        c.row_factory = sqlite3.Row
        _local.supp = c
    return c

_ENGINE = None
_ENGINE_LOCK = threading.Lock()

def _engine():
    global _ENGINE
    if _ENGINE is None:
        with _ENGINE_LOCK:
            if _ENGINE is None:
                _ENGINE = amp_search.AmpSearch(DB_PATH)
    return _ENGINE

# ── 同序列數值衝突快取（supplement.db 的 value_diff_pairs） ─────
_CONFLICT_CACHE = None
_CONFLICT_CACHE_LOCK = threading.Lock()

def _value_conflicts_map(force=False):
    """seq_key → [conflict rows]，來自 supplement.db 的 value_diff_pairs。"""
    global _CONFLICT_CACHE
    if _CONFLICT_CACHE is not None and not force:
        return _CONFLICT_CACHE
    with _CONFLICT_CACHE_LOCK:
        if _CONFLICT_CACHE is not None and not force:
            return _CONFLICT_CACHE
        m = {}
        sdb = _supp_db()
        if sdb is not None:
            has = sdb.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='value_diff_pairs'"
            ).fetchone()
            if has:
                for r in sdb.execute(
                        "SELECT seq_key, removed_source_folder, removed_value_num, "
                        "dbaasp_value_num, dbaasp_value_text, ind_family, org_group "
                        "FROM value_diff_pairs"):
                    m.setdefault(r['seq_key'], []).append({
                        'source': r['removed_source_folder'],
                        'removed_value': r['removed_value_num'],
                        'dbaasp_value': r['dbaasp_value_num'],
                        'dbaasp_value_text': r['dbaasp_value_text'],
                        'family': r['ind_family'],
                        'org_group': r['org_group'],
                    })
        _CONFLICT_CACHE = m
    return _CONFLICT_CACHE

def _conflict_info(seq_key):
    if not seq_key:
        return None
    items = _value_conflicts_map().get(seq_key)
    if not items:
        return None
    return {
        'count': len(items),
        'sources': sorted({i['source'] for i in items if i['source']}),
        'items': items[:20],
    }

# ── 理化性質快取 ─────────────────────────────────────────────────
_PCACHE = {}
_PCACHE_LOCK = threading.Lock()

def _props(seq_key, length=None):
    """seq_key → 理化性質（記憶體快取；| 多聚體依整條分子計算）。"""
    with _PCACHE_LOCK:
        p = _PCACHE.get(seq_key)
    if p is not None:
        return p
    p = peptide_props.compute(seq_key.replace('|', ''))
    with _PCACHE_LOCK:
        _PCACHE[seq_key] = p
    return p

# ── 統計工具（純標準庫） ─────────────────────────────────────────
def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None

def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0

def _var(xs, mean):
    if len(xs) < 2:
        return 0.0
    return sum((x - mean) ** 2 for x in xs) / (len(xs) - 1)

def _pctl(sorted_xs, p):
    if not sorted_xs:
        return None
    k = (len(sorted_xs) - 1) * p
    lo = int(math.floor(k))
    hi = int(math.ceil(k))
    if lo == hi:
        return sorted_xs[lo]
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (k - lo)

def _betacf(a, b, x):
    MAXIT, EPS, FPMIN = 300, 3e-12, 1e-300
    qab, qap, qam = a + b, a + 1, a - 1
    c, d = 1.0, 1.0 - qab * x / qap
    if abs(d) < FPMIN: d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN: d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN: c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN: d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN: c = FPMIN
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < EPS:
            break
    return h

def _betai(a, b, x):
    if x <= 0.0: return 0.0
    if x >= 1.0: return 1.0
    ln_bt = (math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
             + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(ln_bt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(ln_bt) * _betacf(b, a, 1.0 - x) / b

def _t_two_sided_p(t, df):
    if df <= 0:
        return None
    return _betai(df / 2.0, 0.5, df / (df + t * t))

def _mann_whitney(a, b):
    """回傳 (U, p)；p 為正態近似雙尾（含 tie 修正）。"""
    na, nb = len(a), len(b)
    n = na + nb
    if na < 1 or nb < 1 or n < 3:
        return None, None
    combined = sorted([(v, 0) for v in a] + [(v, 1) for v in b], key=lambda t: t[0])
    ranks = [0.0] * n
    tie = 0.0
    i = 0
    while i < n:
        j = i
        while j + 1 < n and combined[j + 1][0] == combined[i][0]:
            j += 1
        ravg = (i + j + 2) / 2.0
        for k in range(i, j + 1):
            ranks[k] = ravg
        cnt = j - i + 1
        tie += cnt ** 3 - cnt
        i = j + 1
    R1 = sum(r for r, grp in zip(ranks, combined) if grp == 0)
    U1 = R1 - na * (na + 1) / 2.0
    mu = na * nb / 2.0
    sigma2 = na * nb / 12.0 * ((n + 1) - tie / (n * (n - 1)))
    if sigma2 <= 0:
        return U1, None
    z = (U1 - mu) / math.sqrt(sigma2)
    return U1, math.erfc(abs(z) / math.sqrt(2.0))

# ── 快取（統計類，重啟時載入） ────────────────────────────────────
_stats_cache = None

def _load_stats():
    return {
        'total_records': _q1('SELECT COUNT(*) AS c FROM records')['c'],
        'total_peptides': _q1('SELECT COUNT(*) AS c FROM peptides')['c'],
        'families': {r['ind_family']: r['c'] for r in _q('SELECT ind_family, COUNT(*) AS c FROM records GROUP BY 1')},
        'orgs': {r['org_group']: r['c'] for r in _q('SELECT org_group, COUNT(*) AS c FROM records WHERE org_group IS NOT NULL GROUP BY 1')},
        'sources': {r['source_folder']: r['c'] for r in _q('SELECT source_folder, COUNT(*) AS c FROM records WHERE source_folder IS NOT NULL GROUP BY 1')},
        'built_at': _q1("SELECT value AS c FROM meta WHERE key='built_at'") and _q1("SELECT value AS c FROM meta WHERE key='built_at'")['c'],
        'dedup': _q1("SELECT value AS c FROM meta WHERE key='dedup'") and _q1("SELECT value AS c FROM meta WHERE key='dedup'")['c'],
    }

def _histogram(vals, lo_exp=-2.0, hi_exp=4.0, step=0.25):
    """1/4 decade 分箱。vals 為 float 列表。"""
    nb = int(round((hi_exp - lo_exp) / step))
    buckets = []
    for i in range(nb):
        lo = lo_exp + i * step
        hi = lo + step
        buckets.append({'label': f'{10**lo:g}~{10**hi:g}', 'lo': 10 ** lo, 'hi': 10 ** hi, 'n': 0})
    for v in vals:
        if v <= 0:
            continue
        e = math.log10(v)
        idx = int((e - lo_exp) / step)
        if 0 <= idx < nb:
            buckets[idx]['n'] += 1
    return buckets

def _analytics():
    c = _db()
    vals_mic = [r[0] for r in c.execute(
        "SELECT value_ugml FROM records WHERE ind_family='MIC' AND is_valid=1")]
    vals_all = [r[0] for r in c.execute(
        "SELECT value_ugml FROM records WHERE is_valid=1")]
    mic_hist = _histogram(vals_mic)
    mic_hist_out = {'buckets': mic_hist, 'total': len(vals_mic)}
    all_hist = _histogram(vals_all, lo_exp=-2.0, hi_exp=4.0)
    all_hist_out = {'buckets': all_hist, 'total': len(vals_all)}

    # MIC 分位摘要（依菌種）
    mic_rows = [r for r in c.execute(
        "SELECT org_group, value_ugml v FROM records "
        "WHERE ind_family='MIC' AND is_valid=1")]
    by_org = {}
    for org, v in mic_rows:
        if org:
            by_org.setdefault(org, []).append(v)
    mic_summary = {}
    for org, vs in by_org.items():
        s = sorted(vs)
        mic_summary[org] = {
            'n': len(s), 'min': s[0], 'p25': _pctl(s, .25), 'median': _pctl(s, .5),
            'p75': _pctl(s, .75), 'max': s[-1],
        }

    # 序列長度分佈
    def _i(v):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None
    len_rows = c.execute("SELECT seq_len, COUNT(*) AS c FROM records "
                         "WHERE seq_len IS NOT NULL GROUP BY seq_len").fetchall()
    intlens = [int(float(r[0])) for r in len_rows if _f(r[0]) is not None]
    max_len = max(intlens, default=0)
    lb = 5
    lbuckets = [{'lo': i * lb + 1, 'hi': (i + 1) * lb, 'n': 0} for i in range((max_len // lb) + 1)]
    cnt_by_len = {}
    for r in len_rows:
        L = _i(r[0])
        if L is not None:
            cnt_by_len[L] = r[1]
    for L, n in cnt_by_len.items():
        idx = (L - 1) // lb
        if idx < len(lbuckets):
            lbuckets[idx]['n'] += n
        else:
            lbuckets.append({'lo': idx * lb + 1, 'hi': L, 'n': n})

    # 活性紀錄數最高的肽
    top = [dict(r) for r in c.execute("""
        SELECT seq_key, COUNT(*) AS n, COUNT(DISTINCT org_group) AS n_org
        FROM records WHERE seq_key IS NOT NULL GROUP BY seq_key
        ORDER BY n DESC LIMIT 20""")]
    disp = {r['seq_key']: (r['seq_display'], r['length']) for r in c.execute(
        'SELECT seq_key, seq_display, length FROM peptides')}
    top_peptides = []
    for t in top:
        d = disp.get(t['seq_key'], ('', None))
        top_peptides.append({'seq_display': d[0], 'length': d[1],
                             'n_records': t['n'], 'n_org': t['n_org'],
                             'seq_key': t['seq_key']})

    # 選擇性（MIC 與 HC50 兼具）
    sel = [dict(r) for r in c.execute("""
        SELECT seq_key,
               COUNT(CASE WHEN ind_family='MIC' THEN 1 END) AS n_mic,
               COUNT(CASE WHEN is_hc50=1 THEN 1 END) AS n_hc
        FROM records WHERE seq_key IS NOT NULL
        GROUP BY seq_key
        HAVING n_mic > 0 AND n_hc > 0
        ORDER BY n_mic + n_hc DESC LIMIT 30""")]
    selectivity = []
    for s in sel:
        d = disp.get(s['seq_key'], ('', None))
        selectivity.append({'seq_display': d[0], 'length': d[1],
                           'n_mic': s['n_mic'], 'n_hc': s['n_hc'], 'seq_key': s['seq_key']})

    c2 = _db()
    org_counts = {r[0]: r[1] for r in c2.execute(
        "SELECT org_group, COUNT(*) FROM records WHERE org_group IS NOT NULL GROUP BY 1")}
    fam_counts = {r[0]: r[1] for r in c2.execute(
        "SELECT ind_family, COUNT(*) FROM records GROUP BY 1")}
    src_counts = {r[0]: r[1] for r in c2.execute(
        "SELECT source_folder, COUNT(*) FROM records WHERE source_folder IS NOT NULL GROUP BY 1")}
    return {
        'orgs': {o: {'key': o, 'n': n} for o, n in org_counts.items()},
        'families': fam_counts,
        'sources': src_counts,
        'mic_histogram': mic_hist_out,
        'value_histogram': all_hist_out,
        'length_histogram': {'buckets': lbuckets, 'max_len': max_len},
        'top_peptides': top_peptides,
        'selectivity': selectivity,
        'mic_summary': mic_summary,
    }

_analytics_cache = None

def _facets(qs=None):
    """篩選器選項。

    支援 org / family 參數做「級聯連動」：
      - org   ：只回傳該菌種實際存在的 indicator / unit / comparison / source
      - family：再依指標家族縮小 indicator
    orgs 名單本身永遠完整（那是菌種選擇器，不能自我限縮）。
    """
    qs = qs or {}
    org = (qs.get('org', [''])[0] or '').strip()
    family = (qs.get('family', [''])[0] or '').strip()
    c = _db()
    org_rows = c.execute("""
        SELECT org_group, MAX(org_label) AS label, MAX(org_zh) AS zh, COUNT(*) AS c
        FROM records WHERE org_group IS NOT NULL AND org_group != ''
        GROUP BY org_group""").fetchall()
    orgs = [{'key': r['org_group'], 'label': r['label'] or '', 'zh': r['zh'] or '',
             'n': r['c']} for r in
            sorted(org_rows, key=lambda r: ORG_ORDER.index(r['org_group'])
                   if r['org_group'] in ORG_ORDER else 99)]

    base, params = [], []
    if org and org != 'ALL':
        base.append('org_group=?'); params.append(org)
    if family and family != 'ALL':
        base.append('ind_family=?'); params.append(family)

    def facet(col, extra=()):
        """col 的計數表；base 條件與 extra 條件都用 AND 正確串接。"""
        conds = list(base) + [e for e in extra]
        sql = f'SELECT {col}, COUNT(*) FROM records'
        if conds:
            sql += ' WHERE ' + ' AND '.join(conds)
        sql += ' GROUP BY 1'
        return {r[0]: r[1] for r in c.execute(sql, params)}

    return {
        'orgs': orgs,
        'org': org or 'ALL',
        'family': family or 'ALL',
        'families': facet('ind_family'),
        'indicators': facet('indicator', ("indicator IS NOT NULL", "indicator != ''")),
        'units': facet('unit', ("unit IS NOT NULL", "unit != ''")),
        'comparisons': facet('cmp_norm', ("cmp_norm IS NOT NULL", "cmp_norm != ''")),
        'sources': facet('source_folder', ("source_folder IS NOT NULL",)),
    }

def _meta():
    return {
        'version': VERSION,
        'stats': _load_stats(),
        'org_labels': {r['org_group']: {'label': r['org_label'], 'zh': r['org_zh']}
                       for r in _q('SELECT DISTINCT org_group, org_label, org_zh FROM files '
                                   'WHERE org_group IS NOT NULL')},
        'field_labels': amp_search.FIELD_LABELS,
        'record_fields': amp_search.RECORD_FIELDS,
        'files': _q('SELECT src_tag, org_group, org_label, org_zh, n_rows FROM files '
                     'ORDER BY org_group, src_tag'),
    }

def _scatter():
    """MIC vs HC50 散佈點：兩軸皆為 µg/ml。"""
    c = _db()
    rows = [dict(r) for r in c.execute("""
        SELECT seq_key,
               MIN(CASE WHEN ind_family='MIC' AND org_group<>'HC' THEN value_ugml END) AS best_mic,
               MIN(CASE WHEN is_hc50=1 THEN value_ugml END) AS best_hc50
        FROM records WHERE is_valid=1
        GROUP BY seq_key HAVING best_mic IS NOT NULL AND best_hc50 IS NOT NULL""")]
    names = {}
    for r in c.execute("SELECT seq_key, seq_display, length FROM peptides"):
        names[r['seq_key']] = (r['seq_display'], r['length'])
    points = []
    for r in rows:
        mic, hc = r['best_mic'], r['best_hc50']
        if mic is None or hc is None or mic <= 0 or hc <= 0:
            continue
        d = names.get(r['seq_key'], ('', None))
        points.append({'sequence': d[0] or r['seq_key'], 'name': d[0] or '',
                       'length': d[1], 'mic_ugml': mic, 'hc50_ugml': hc,
                       'si': hc / mic, 'seq_key': r['seq_key']})
    points.sort(key=lambda p: -p['si'])
    if len(points) > 4000:
        points = points[:4000]
    return {'points': points, 'total': len(points)}

# ── records 查詢/匯出 ────────────────────────────────────────────
REC_SORT = {
    'rid': 'rid', 'series_id': 'series_id', 'data_id': 'data_id',
    'name': 'name', 'length': 'seq_len', 'organism': 'org_group',
    'indicator': 'indicator', 'value': 'value_num', 'unit': 'unit',
    'source': 'source_folder', 'medium': 'medium', 'cfu': 'cfu',
}

def _records_where(qs):
    c, p = [], []
    q = qs.get('q', [''])[0].strip()
    if q:
        c.append("(name LIKE ? OR sequence LIKE ? OR data_id LIKE ? "
                 "OR target_raw LIKE ? OR series_id LIKE ?)")
        p += [f'%{q}%'] * 5
    org = qs.get('org', [''])[0]
    if org and org != 'ALL':
        c.append('org_group=?'); p.append(org)
    family = qs.get('family', [''])[0]
    if family and family != 'ALL':
        c.append('ind_family=?'); p.append(family)
    indicator = qs.get('indicator', [''])[0]
    if indicator and indicator != 'ALL':
        c.append('indicator=?'); p.append(indicator)
    source = qs.get('source', [''])[0]
    if source and source != 'ALL':
        c.append('source_folder=?'); p.append(source)
    unit = qs.get('unit', [''])[0]
    if unit and unit != 'ALL':
        c.append('unit=?'); p.append(unit)
    comparison = qs.get('comparison', [''])[0]
    if comparison and comparison != 'ALL':
        c.append('cmp_norm=?'); p.append(comparison)
    vmin = qs.get('min_value', [''])[0]
    vmax = qs.get('max_value', [''])[0]
    if vmin:
        c.append('CAST(value_num AS REAL) >= ?'); p.append(float(vmin))
    if vmax:
        c.append('CAST(value_num AS REAL) <= ?'); p.append(float(vmax))
    return (' AND '.join(c), p)

def _record_out(row):
    d = dict(row)
    d['value_display'] = _engine()._value_display(d)
    d['hc50_src'] = ''
    if d.get('is_hc50') == 1:
        cm = (d.get('cmp_norm') or '').strip()
        d['hc50_src'] = ('formal' if (cm in ('', '=') and d.get('ind_family') in ('HC50', 'Hemolysis'))
                         else 'nonformal')
    return d

def _api_records(qs):
    where, params = _records_where(qs)
    page = int(qs.get('page', ['1'])[0] or 1)
    page_size = int(qs.get('page_size', ['50'])[0] or 50)
    page_size = min(max(page_size, 1), 500)
    sort = qs.get('sort', ['rid'])[0]
    order = qs.get('order', ['asc'])[0]
    total = _q1(f'SELECT COUNT(*) AS c FROM records'
                + (' WHERE ' + where if where else ''), params)['c']
    total_pages = max(1, math.ceil(total / page_size))
    page = min(max(page, 1), total_pages)
    col = REC_SORT.get(sort, 'rid')
    dirn = 'DESC' if order == 'desc' else 'ASC'
    if col == 'value_num':
        order_sql = f"(value_num IS NULL) {dirn}, CAST(value_num AS REAL) {dirn}"
    else:
        order_sql = f"{col} {dirn}"
    rows = _db().execute(
        f'SELECT * FROM records'
        + (' WHERE ' + where if where else '')
        + f' ORDER BY {order_sql} LIMIT ? OFFSET ?',
        params + [page_size, (page - 1) * page_size]).fetchall()
    out = [_record_out(r) for r in rows]
    return {'records': out, 'total': total, 'total_pages': total_pages,
            'page': page, 'page_size': page_size}

DEFAULT_EXPORT_COLS = [
    'rid', 'series_id', 'data_id', 'name', 'sequence', 'seq_len_text', 'org_group',
    'organism_norm', 'indicator', 'value_display', 'unit', 'comparison',
    'concentration', 'target_raw', 'medium', 'ph', 'cfu', 'source_folder',
    'src_tag', 'reference', 'url', 'dbaasp_id', 'assay_group', 'ind_family',
    'value_num', 'seq_key', 'record_key', 'owner_peptide_id',
]

def _api_records_export(qs, out):
    where, params = _records_where(qs)
    cols_param = qs.get('columns', [''])[0]
    cols = [c.strip() for c in cols_param.split(',') if c.strip()] if cols_param else list(DEFAULT_EXPORT_COLS)
    valid = {c for c in _db().execute('PRAGMA table_info(records)')} | {'value_display'}
    cols = [c for c in cols if c in valid] or list(DEFAULT_EXPORT_COLS)
    rows = _db().execute(
        f'SELECT * FROM records' + (' WHERE ' + where if where else ''), params).fetchall()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        d = _record_out(r)
        w.writerow([d.get(c, '') if c != 'value_display' else d['value_display'] for c in cols])
    text = '\ufeff' + buf.getvalue()
    out.send_response(200)
    out.send_header('Content-Type', 'text/csv; charset=utf-8')
    out.send_header('Content-Disposition',
                    "attachment; filename=\"records_export.csv\"; "
                    "filename*=UTF-8''records_export.csv")
    out.send_header('Content-Length', str(len(text.encode('utf-8'))))
    out.end_headers()
    out.wfile.write(text.encode('utf-8'))

# ── peptides 清單（依菌種瀏覽／效力排序） ─────────────────────────
def _peptide_agg(org=''):
    """seq_key → 最佳 MIC / HC50 / 筆數（皆為 µg/ml，排除 0/負值）。

    org 指定時 MIC 只取該菌種；HC50 為序列固有測定、不隨菌種。
    """
    c = _db()
    sql = """
        SELECT seq_key,
               MIN(CASE WHEN is_hc50=1 THEN value_ugml END) AS best_hc50,
               COUNT(CASE WHEN is_hc50=1 THEN 1 END) AS n_hc50,
               COUNT(*) AS n_total
        FROM records WHERE is_valid=1 AND seq_key IS NOT NULL
        GROUP BY seq_key"""
    g = {r['seq_key']: dict(r) for r in c.execute(sql)}
    mic_sql = ("SELECT seq_key, MIN(value_ugml) AS best_mic, "
               "COUNT(*) AS n_mic FROM records "
               "WHERE is_valid=1 AND ind_family='MIC' AND seq_key IS NOT NULL")
    if org:
        mic_sql += ' AND org_group=?'
    mic_sql += ' GROUP BY seq_key'
    mic_rows = c.execute(mic_sql, (org,) if org else ()).fetchall()
    for r in mic_rows:
        d = g.setdefault(r['seq_key'], {'best_hc50': None,
                                         'n_hc50': 0, 'n_total': 0})
        d['best_mic'] = r['best_mic']
        d['n_mic'] = r['n_mic']
        if org:
            d['n_org'] = r['n_mic']
    return g

_NAME_CACHE = None

def _names():
    global _NAME_CACHE
    if _NAME_CACHE is None:
        c = _db()
        m = {}
        for r in c.execute("SELECT seq_key, name FROM records "
                           "WHERE name IS NOT NULL AND name != '' AND seq_key IS NOT NULL"):
            m.setdefault(r['seq_key'], r['name'])
        _NAME_CACHE = m
    return _NAME_CACHE

def _peptide_browse(qs):
    org = qs.get('org', ['ALL'])[0]
    page = int(qs.get('page', ['1'])[0] or 1)
    page_size = int(qs.get('page_size', ['50'])[0] or 50)
    sort = qs.get('sort', ['potency'])[0]
    q = qs.get('q', [''])[0].strip()
    metric = 'hc50' if org == 'HC' else 'mic'

    agg = _peptide_agg(org if org != 'ALL' else '')
    peps = {r['seq_key']: r for r in _q('SELECT seq_key, seq_display, length, n_records '
                                         'FROM peptides')}
    cand = []
    for key, a in agg.items():
        p = peps.get(key)
        if p is None:
            continue
        cand.append((key, p, a))

    # 選定菌種時只列「該菌種有活性資料」的胜肽（ALL 才列全部 18,895 筆）
    if org != 'ALL':
        org_keys = {r[0] for r in _db().execute(
            "SELECT DISTINCT seq_key FROM records "
            "WHERE org_group=? AND seq_key IS NOT NULL AND is_valid=1", (org,))}
        cand = [t for t in cand if t[0] in org_keys]

    # 名稱 / 長度 / 理化性質範圍篩選
    if q:
        like = q.upper()
        cand = [(k, p, a) for k, p, a in cand
                if like in (p['seq_display'] or '').upper()
                or like in (_names().get(k, '') or '').upper()]
    for lo, hi, attr in (
            (qs.get('min_len', [''])[0], qs.get('max_len', [''])[0], 'length'),
            (qs.get('min_charge', [''])[0], qs.get('max_charge', [''])[0], 'charge'),
            (qs.get('min_mw', [''])[0], qs.get('max_mw', [''])[0], 'mw'),
            (qs.get('min_pi', [''])[0], qs.get('max_pi', [''])[0], 'pi')):
        if lo or hi:
            def keep(k, p, a, lo=lo, hi=hi, attr=attr):
                v = p['length'] if attr == 'length' else _props(k, p['length']).get(
                    'molecular_weight' if attr == 'mw' else 'net_charge' if attr == 'charge'
                    else 'isoelectric_point')
                if v is None:
                    return False
                return (not lo or v >= float(lo)) and (not hi or v <= float(hi))
            cand = [t for t in cand if keep(*t)]

    props_of = {k: _props(k, p['length']) for k, p, _ in cand}

    def sort_key(t):
        k, p, a = t
        pr = props_of[k]
        if sort == 'potency':
            if metric == 'hc50':
                v = a.get('best_hc50')
                return (1 if v is None else 0, -(v or 0))
            v = a.get('best_mic')
            return (0 if v is not None else 1, v or 0)
        if sort == 'org':
            return -(a.get('n_org') or a.get('n_mic') or 0)
        if sort == 'all':
            return -p['n_records']
        if sort == 'si':
            mic, hc = a.get('best_mic'), a.get('best_hc50')
            si = (hc / mic) if (mic and hc) else None
            return (1 if si is None else 0, -(si or 0))
        m = {'charge': 'net_charge', 'mw': 'molecular_weight', 'pi': 'isoelectric_point',
             'gravy': 'gravy', 'boman': 'boman', 'hphob': 'hydrophobic_moment'}.get(sort)
        v = pr.get(m) if m else None
        return (1 if v is None else 0, v or 0)

    cand.sort(key=sort_key)
    total = len(cand)
    pages = max(1, math.ceil(total / page_size))
    page = min(max(page, 1), pages)
    page_items = cand[(page - 1) * page_size: page * page_size]

    c = _db()
    out = []
    for key, p, a in page_items:
        pr = props_of[key]
        best_mic = a.get('best_mic')
        cmp_ = None
        note_ = None
        if best_mic is not None:
            rows_ = c.execute(
                "SELECT cmp_norm, value_note FROM records WHERE seq_key=? "
                "AND ind_family='MIC' AND is_valid=1 AND value_ugml=?", (key, best_mic)).fetchall()
            # 同值多筆時優先採「=」（高於／低於 v 只是界限）
            cmps = [(r[0] or '') for r in rows_]
            cmp_ = next((cv for cv in cmps if cv in ('', '=')), cmps[0] if cmps else '')
            if cmp_ in ('=', 'None'):
                cmp_ = ''
            note_ = next((r[1] for r in rows_ if r[1]), None)
        mic_all = a.get('best_mic') if not org or org == 'ALL' else a.get('best_mic')
        hc = a.get('best_hc50')
        si = (hc / mic_all) if (mic_all and mic_all > 0 and hc and hc > 0) else None
        out.append({
            'pid': None,
            'seq_key': key, 'name': _names().get(key, ''),
            'seq_display': p['seq_display'], 'length': p['length'],
            'mw': pr.get('molecular_weight'), 'charge': pr.get('net_charge'),
            'pi': pr.get('isoelectric_point'), 'gravy': pr.get('gravy'),
            'boman': pr.get('boman'), 'hphob': pr.get('hydrophobic_moment'),
            'si': si,
            'best_mic_ugml': best_mic, 'best_mic_comparison': cmp_,
            'best_mic_note': note_,
            'n_mic_records': a.get('n_mic') or a.get('n_org') or 0,
            'best_hc50_ugml': hc,
            'hc50_source': hc50_source(key, hc),
            'n_hc50_records': a.get('n_hc50') or 0,
            'n_org_records': a.get('n_org', a.get('n_mic') or p['n_records']),
            'n_records': p['n_records'],
        })
    # 回填 pid（一次查詢）
    if out:
        for o in out:
            r = _q1('SELECT pid AS c FROM peptides WHERE seq_key=?', (o['seq_key'],))
            o['pid'] = r['c'] if r else None
            del o['seq_key']
    return {'peptides': out, 'total': total, 'page': page, 'page_size': page_size,
            'total_pages': pages, 'metric': metric, 'org': org}

# ── 跨菌種熱圖 / 散佈 / 統計分布 / 比較 ─────────────────────────
def _heatmap(qs):
    org = qs.get('org', [''])[0]
    limit = min(int(qs.get('limit', ['50'])[0] or 50), 200)
    orgs = [org] if org in ORG_ORDER else list(ORG_ORDER)
    c = _db()
    keys = [r[0] for r in c.execute(
        "SELECT seq_key FROM (SELECT seq_key, COUNT(*) AS c FROM records "
        "WHERE seq_key IS NOT NULL AND is_valid=1 GROUP BY seq_key "
        "ORDER BY c DESC LIMIT ?)", (limit,))]
    pmap = {r['seq_key']: r for r in c.execute(
        'SELECT seq_key, seq_display, length FROM peptides')}
    nmap = _names()
    recs = []
    for i in range(0, len(keys), 200):
        chunk = keys[i:i + 200]
        recs += [dict(r) for r in c.execute(
            'SELECT seq_key, org_group, ind_family, indicator, value_ugml, cmp_norm, is_hc50 '
            f'FROM records WHERE seq_key IN ({",".join("?" * len(chunk))})', chunk)]
    per = {}
    for r in recs:
        per.setdefault(r['seq_key'], []).append(r)
    out = []
    for k in keys:
        cells = {}
        for o in orgs:
            mine = [x for x in per.get(k, []) if x['org_group'] == o]
            if not mine:
                continue
            if o == 'HC':
                fams = [(1, 'HC50')]
            else:
                fams = [(None, 'MIC'), (None, 'MBC'), (None, 'IC50')]
            for hc_flag, metric in fams:
                vs = [float(x['value_ugml']) for x in mine
                      if (x['is_hc50'] == 1 if hc_flag else x['ind_family'] == metric)
                      and x['value_ugml'] is not None]
                if vs:
                    cells[o] = {'ugml': min(vs), 'metric': metric}
                    break
        if not cells:
            continue
        d = pmap.get(k, {'seq_display': k, 'length': None})
        out.append({'name': nmap.get(k, '') or d['seq_display'],
                    'seq_display': d['seq_display'], 'seq_key': k, 'cells': cells})
    org_labels = {r['org_group']: {'label': r['org_label'], 'zh': r['org_zh']}
                  for r in _q('SELECT DISTINCT org_group, org_label, org_zh FROM files '
                              'WHERE org_group IS NOT NULL')}
    return {'organisms': orgs, 'org_labels': org_labels, 'peptides': out, 'org': org}

def _org_cells(key, peps_agg=None):
    """seq_key → {org: {ugml, metric, comparison, indicator}}。"""
    c = _db()
    rows = c.execute(
        "SELECT org_group, ind_family, indicator, MIN(value_ugml) AS v, cmp_norm, is_hc50 "
        'FROM records WHERE seq_key=? AND is_valid=1 '
        "AND (ind_family IN ('MIC','MBC','IC50') OR is_hc50=1) "
        'GROUP BY org_group, ind_family, indicator', (key,)).fetchall()
    cells = {}
    for o in ORG_ORDER:
        mine = [r for r in rows if r['org_group'] == o]
        if not mine:
            continue
        pref = ['HC50'] if o == 'HC' else ['MIC', 'MBC', 'IC50']
        for fam in pref:
            hit = [r for r in mine
                   if (r['is_hc50'] == 1 if fam == 'HC50' else r['ind_family'] == fam)]
            if hit:
                best = min(hit, key=lambda r: r['v'])
                cells[o] = {'ugml': best['v'],
                            'metric': 'hc50' if o == 'HC' else fam.lower(),
                            'comparison': best['cmp_norm'] or '',
                            'indicator': best['indicator']}
                if o == 'HC':
                    cells[o]['source'] = hc50_source(key, best['v'])
                break
    return cells

def _compare(qs):
    pids = [p for p in qs.get('pids', [''])[0].split(',') if p][:6]
    c = _db()
    peps = []
    for pid in pids:
        row = c.execute('SELECT seq_key FROM peptides WHERE pid=?', (pid,)).fetchone()
        if not row:
            continue
        key = row['seq_key']
        p = peps_row = c.execute(
            'SELECT seq_display, length FROM peptides WHERE pid=?', (pid,)).fetchone()
        pr = _props(key, p['length'])
        cells = _org_cells(key)
        mic = min((v['ugml'] for v in cells.values() if v['metric'] == 'mic'), default=None)
        mic_cmp = next((v['comparison'] for v in cells.values() if v['metric'] == 'mic'), '')
        hc = min((v['ugml'] for v in cells.values() if v['metric'] == 'hc50'), default=None)
        hc_cmp = next((v['comparison'] for v in cells.values() if v['metric'] == 'hc50'), '')
        si = (hc / mic) if (mic and mic > 0 and hc and hc > 0) else None
        peps.append({
            'pid': int(pid), 'name': _names().get(key, ''), 'sequence': p['seq_display'],
            'seq_key': key, 'length': p['length'],
            'mw': pr.get('molecular_weight'), 'charge': pr.get('net_charge'),
            'pi': pr.get('isoelectric_point'), 'gravy': pr.get('gravy'),
            'boman': pr.get('boman'), 'hphob': pr.get('hydrophobic_moment'),
            'si': si, 'mic_ugml': mic, 'mic_comparison': mic_cmp,
            'hc50_ugml': hc, 'hc50_comparison': hc_cmp,
            'hc50_source': hc50_source(key, hc),
            'n_records': _q1('SELECT COUNT(*) AS c FROM records WHERE seq_key=?', (key,))['c'],
            'orgs_present': sorted({v for v in cells}),
            'org_cells': cells,
        })
    return {'peptides': peps, 'org_order': ORG_ORDER}

def _statistics(qs):
    metric = qs.get('metric', ['MIC'])[0]
    fam_filter = None if metric == 'ALL' else metric
    c = _db()
    base = ("SELECT value_ugml, org_group, ind_family, source_folder FROM records "
            "WHERE is_valid=1")
    if fam_filter:
        base += " AND ind_family=?"
        rows = c.execute(base, (fam_filter,)).fetchall()
    else:
        rows = c.execute(base).fetchall()
    vals = [r for r in rows if _f(r['value_ugml']) is not None]

    def dist_of(xs):
        if not xs:
            return {'n': 0}
        s = sorted(xs)
        m = _mean(s)
        return {'n': len(s), 'min': s[0], 'p25': _pctl(s, .25), 'median': _pctl(s, .5),
                'p75': _pctl(s, .75), 'max': s[-1], 'mean': m, 'sd': math.sqrt(_var(s, m))}

    # 分布（group_by）
    group_by = qs.get('group_by', [''])[0]
    distribution = {}
    if group_by:
        buckets = {}
        for r in vals:
            v = _f(r['value_ugml'])
            buckets.setdefault(r[group_by] or '(blank)', []).append(v)
        distribution = {g: dist_of(vs) for g, vs in buckets.items()}
    resp = {'metric': metric, 'distribution': distribution}

    # 雙群比較
    oa, ob = qs.get('org_a', [''])[0], qs.get('org_b', [''])[0]
    if oa and ob:
        a = [v for r, v in ((_f(r['value_ugml']), _f(r['value_ugml']))
                            for r in vals if r['org_group'] == oa) if v is not None]
        b = [v for r, v in ((_f(r['value_ugml']), _f(r['value_ugml']))
                            for r in vals if r['org_group'] == ob) if v is not None]
        if len(a) >= 2 and len(b) >= 2:
            ma, mb = _mean(a), _mean(b)
            va, vb = _var(a, ma), _var(b, mb)
            na, nb = len(a), len(b)
            den = math.sqrt(va / na + vb / nb)
            t = ((ma - mb) / den) if den > 0 else 0.0
            df = ((va / na + vb / nb) ** 2) / (
                (va / na) ** 2 / (na - 1) + (vb / nb) ** 2 / (nb - 1)) if den > 0 else 0
            p_t = _t_two_sided_p(abs(t), df) if df > 0 else None
            U, p_mw = _mann_whitney(a, b)
            sp2 = ((na - 1) * va + (nb - 1) * vb) / (na + nb - 2)
            d = ((ma - mb) / math.sqrt(sp2)) if sp2 > 0 else 0.0
            resp['comparison'] = {
                'n_a': na, 'n_b': nb, 'median_a': _pctl(sorted(a), .5),
                'median_b': _pctl(sorted(b), .5), 'mean_a': ma, 'mean_b': mb,
                'sd_a': math.sqrt(va), 'sd_b': math.sqrt(vb),
                't_stat': t, 'df': int(round(df)), 'p_ttest': p_t,
                'mann_whitney_U': U, 'p_mann_whitney': p_mw,
                'cohens_d': d, 'significant_005':
                    (p_t is not None and p_t < 0.05) or (p_mw is not None and p_mw < 0.05),
            }
        else:
            resp['comparison'] = {'error': '資料不足（每群至少需 2 筆數值）'}
    return resp

def _to_ugml(v, u, mw):
    """value_num + unit + 分子量 → µg/ml（規則集中在 activity.py）。

    保留給舊呼叫端；新 SQL 請直接用 records.value_ugml。
    """
    if v in (None, ''):
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    ugml, _note, _invalid = activity.value_rows(v, None, u, mw)
    return ugml

def _fam_of(ind_family, indicator):
    if ind_family == 'HC50':
        return 'HC50'
    if ind_family == 'Hemolysis' and '50%' in (indicator or ''):
        return 'HC50'
    return ind_family

def _seq_best_values(key, org='', mw=None):
    """seq_key → {mic, hc50, n_mic, n_hc}（µg/ml，unit 換算）。
    org 只限定 MIC（胜肽對該菌種效力）；HC50（溶血）為胜肽固有測定、不隨菌種變，
    與 _peptide_agg/_scatter 慣例一致。"""
    c = _db()
    d = {'mic': None, 'hc50': None, 'n_mic': 0, 'n_hc': 0}
    # HC50（全庫，不隨菌種）
    for r in c.execute(
            "SELECT value_ugml v FROM records WHERE seq_key=? AND is_hc50=1",
            (key,)):
        v = r['v']
        if v is None:
            continue
        d['n_hc'] += 1
        if d['hc50'] is None or v < d['hc50']:
            d['hc50'] = v
    # MIC（依 org 限定）
    sql = ("SELECT value_ugml v FROM records WHERE seq_key=? AND is_valid=1 "
           "AND ind_family='MIC'")
    params = [key]
    if org and org != 'ALL':
        sql += ' AND org_group=?'
        params.append(org)
    for r in c.execute(sql, params):
        v = r['v']
        if v is None:
            continue
        d['n_mic'] += 1
        if d['mic'] is None or v < d['mic']:
            d['mic'] = v
    return d

# ── SI 專區：同序列同時具 MIC 與 HC50（50% Hemolysis 代理）者 ───
SI_NOTE = ('SI = HC50 / best MIC（HC50 以 50% Hemolysis 為代理；'
           'µM 依分子量換算 µg/ml；MIC 依菌種、HC50 為全庫固有測定）')
SI_MATRIX_NOTE = ('對照表：HC50 為全庫固定值，各菌種以「該菌種最小 MIC」各自算 SI；'
                  '空格＝該序列對該菌種無有效 MIC')

# 「多菌種」模式下納入 SI 計算的菌種（HC 只有 HC50、無 MIC，依定義不列入）
SI_MULTI_ORGS = ('EC', 'PA', 'SA', 'NTM', 'MTB')


def _si_rows(peps, hc_by, n_hc_by, mic_vals, n_mic, min_si, sort):
    """把 (seq_key, org) → MIC 組成可排序的列；mic_vals/n_mic 為 dict。"""
    rows = []
    for (sk, g), m in mic_vals.items():
        if sk not in hc_by:
            continue
        si = hc_by[sk] / m
        if min_si is not None and si < min_si:
            continue
        p = peps.get(sk)
        if not p:
            continue
        pr = _props(sk)
        rows.append({
            'seq_key': sk, 'org': g,
            'name': _names().get(sk, ''),
            'seq_display': p['seq_display'], 'length': p['length'],
            'mic_ugml': round(m, 3), 'hc50_ugml': round(hc_by[sk], 3),
            'hc50_source': hc50_source(sk, hc_by[sk]),
            'si': round(si, 3),
            'mw': pr.get('molecular_weight'), 'charge': pr.get('net_charge'),
            'pi': pr.get('isoelectric_point'),
            'n_mic': n_mic.get((sk, g), 0), 'n_hc': n_hc_by.get(sk, 0),
            'n_org_records': n_mic.get((sk, g), 0),
            'n_records': p['n_records'],
        })
    keyfn = {'mic': lambda x: x['mic_ugml'], 'hc50': lambda x: x['hc50_ugml'],
             'si': lambda x: -x['si']}.get(sort, lambda x: -x['si'])
    rows.sort(key=keyfn)
    return rows


def _si_multi(peps, hc_by, n_hc_by, mic_vals, n_mic, min_si, sort):
    """多菌種 SI：每條序列對每個有 MIC 的菌種各算一次 SI = HC50 / 該菌種 MIC。

    回傳 {'groups': {ORG: [列…]}, 'counts': {ORG: n}}；列與單菌種模式同欄位，
    另加 org / org_label 方便前端直接合併渲染。
    """
    groups, counts = {}, {}
    for g in SI_MULTI_ORGS:
        sub = {k: v for k, v in mic_vals.items() if k[1] == g}
        rows = _si_rows(peps, hc_by, n_hc_by, sub, n_mic, min_si, sort)
        groups[g] = rows
        counts[g] = len(rows)
    return {'groups': groups, 'counts': counts}


def _si_matrix(peps, hc_by, n_hc_by, mic_vals, n_mic):
    """多菌種 SI 對照表：每條序列一列，欄位為各菌種 MIC 與 SI（缺值不補）。"""
    rows = []
    by_seq = {}
    for (sk, g), m in mic_vals.items():
        by_seq.setdefault(sk, {})[g] = m
    for sk, m in by_seq.items():
        if sk not in hc_by:
            continue
        p = peps.get(sk)
        if not p:
            continue
        rec = {'seq_key': sk, 'name': _names().get(sk, ''),
               'seq_display': p['seq_display'], 'length': p['length'],
               'hc50_ugml': round(hc_by[sk], 3),
               'hc50_source': hc50_source(sk, hc_by[sk]),
               'n_hc': n_hc_by.get(sk, 0),
               'n_records': p['n_records'], 'orgs': {}}
        for g, v in m.items():
            rec['orgs'][g] = {'mic': round(v, 3),
                              'si': round(hc_by[sk] / v, 3),
                              'n_mic': n_mic.get((sk, g), 0)}
        rec['n_orgs'] = len(rec['orgs'])
        rec['si_min'] = min(x['si'] for x in rec['orgs'].values())
        rec['si_max'] = max(x['si'] for x in rec['orgs'].values())
        rows.append(rec)
    rows.sort(key=lambda r: (-r['n_orgs'], -r['si_min']))
    return rows

def _si_list(qs):
    org = qs.get('org', [''])[0]
    min_si = qs.get('min_si', [''])[0]
    sort = qs.get('sort', ['si'])[0]
    mode = (qs.get('mode', [''])[0] or 'single').lower()   # single | multi | matrix
    page = int(qs.get('page', ['1'])[0] or 1)
    page_size = int(qs.get('page_size', ['50'])[0] or 50)
    c = _db()
    peps = {r['seq_key']: r for r in c.execute(
        'SELECT seq_key, seq_display, length, n_records FROM peptides')}
    # 全庫同時具 MIC＋HC50 的序列（HC50 為固有測定，不隨菌種；MIC 依 org 限定）
    has_hc = {r[0] for r in c.execute(
        "SELECT DISTINCT seq_key FROM records WHERE is_hc50=1 "
        "AND seq_key IS NOT NULL")}
    both = sorted(has_hc & set(peps))
    # 各菌種可用的 SI 序列數（同時具 MIC＋HC50；供 SI 專區菌種下拉顯示）
    mic_by_org = {}
    for r in c.execute(
            "SELECT DISTINCT org_group, seq_key FROM records WHERE is_valid=1 "
            "AND seq_key IS NOT NULL AND ind_family='MIC' AND org_group IS NOT NULL"):
        mic_by_org.setdefault(r['org_group'], set()).add(r['seq_key'])
    # 「有 SI 可算」＝有 HC50 且至少一個菌種有有效 MIC
    with_mic = set()
    for s in mic_by_org.values():
        with_mic |= s
    common = [sk for sk in both if sk in with_mic]
    org_counts = {'ALL': len(common)}
    for g, s in mic_by_org.items():
        org_counts[g] = len(s & set(common))
    if org and org != 'ALL':
        both = [sk for sk in common if sk in mic_by_org.get(org, set())]
    else:
        both = common
    if not both:
        return {'items': [], 'total': 0, 'page': page, 'page_size': page_size,
                'org': org or 'ALL', 'org_counts': org_counts,
                'mode': mode, 'groups': {}, 'matrix': [], 'note': SI_NOTE}

    def chunked_rows(sql_head, sql_tail, extra_params=()):
        """sql_head + IN(ph) + sql_tail；分塊執行避 SQLite 999 變數上限。"""
        for i in range(0, len(both), 900):
            chunk = both[i:i + 900]
            ph = ','.join('?' * len(chunk))
            for r in c.execute(sql_head + ph + sql_tail,
                               list(chunk) + list(extra_params)):
                yield r

    # HC50：全庫固定值（不分菌種）
    hc_by, n_hc_by = {}, {}
    for r in chunked_rows(
            "SELECT seq_key, value_ugml v FROM records WHERE is_hc50=1 "
            "AND seq_key IN (",
            ")"):
        sk, v = r['seq_key'], r['v']
        if v is None:
            continue
        n_hc_by[sk] = n_hc_by.get(sk, 0) + 1
        if sk not in hc_by or v < hc_by[sk]:
            hc_by[sk] = v

    # MIC：逐 (seq_key, 菌種) 取最小值；單菌種模式只留該菌種
    mic_vals, n_mic = {}, {}
    mic_head = ("SELECT seq_key, org_group, value_ugml v FROM records "
                "WHERE is_valid=1 AND ind_family='MIC' AND seq_key IN (")
    if org and org != 'ALL' and mode == 'single':
        for r in chunked_rows(mic_head, ") AND org_group=?", (org,)):
            sk, v = r['seq_key'], r['v']
            if v is None:
                continue
            key = (sk, r['org_group'])
            n_mic[key] = n_mic.get(key, 0) + 1
            if key not in mic_vals or v < mic_vals[key]:
                mic_vals[key] = v
    else:
        for r in chunked_rows(mic_head, ")"):
            sk, v = r['seq_key'], r['v']
            if v is None:
                continue
            key = (sk, r['org_group'])
            n_mic[key] = n_mic.get(key, 0) + 1
            if key not in mic_vals or v < mic_vals[key]:
                mic_vals[key] = v

    lo = float(min_si) if min_si else None

    # ── 模式 3：多菌種 SI 對照表（每條序列一列，各菌種 MIC／SI 一欄）──
    if mode == 'matrix':
        rows = _si_matrix(peps, hc_by, n_hc_by, mic_vals, n_mic)
        if lo is not None:   # 對照表：SI ≥ 門檻時，任一菌種達標即保留
            rows = [r for r in rows if r['si_max'] >= lo]
        return {'items': [], 'matrix': rows, 'total': len(rows),
                'page': 1, 'page_size': page_size, 'org': org or 'ALL',
                'org_counts': org_counts, 'mode': 'matrix',
                'orgs': list(SI_MULTI_ORGS), 'note': SI_MATRIX_NOTE}

    # ── 模式 2：多菌種分析（每個菌種各一組 SI 排行）──
    if mode == 'multi':
        res = _si_multi(peps, hc_by, n_hc_by, mic_vals, n_mic, lo, sort)
        return {'items': [], 'total': sum(res['counts'].values()),
                'page': 1, 'page_size': page_size, 'org': org or 'ALL',
                'org_counts': org_counts, 'mode': 'multi',
                'orgs': list(SI_MULTI_ORGS), 'counts': res['counts'],
                'groups': res['groups'], 'note': SI_NOTE}

    # ── 模式 1：單菌種（原行為；org=ALL 時每序列只取全庫最小 MIC）──
    want = org if (org and org != 'ALL') else None
    if want is None:
        # 跨菌種聚合回「每序列一列」，與 v1.21 之前的 ALL 行為一致
        agg, agg_n = {}, {}
        for (sk, g), v in mic_vals.items():
            if sk not in agg or v < agg[sk]:
                agg[sk] = v
            agg_n[sk] = agg_n.get(sk, 0) + n_mic.get((sk, g), 0)
        rows = _si_rows(peps, hc_by, n_hc_by,
                        {(sk, 'ALL'): v for sk, v in agg.items()},
                        {(sk, 'ALL'): n for sk, n in agg_n.items()}, lo, sort)
    else:
        rows = _si_rows(peps, hc_by, n_hc_by,
                        {k: v for k, v in mic_vals.items() if k[1] == want},
                        n_mic, lo, sort)
    total = len(rows)
    pages = max(1, math.ceil(total / page_size))
    page = min(max(page, 1), pages)
    return {'items': rows[(page - 1) * page_size: page * page_size],
            'total': total, 'page': page, 'page_size': page_size,
            'org': org or 'ALL', 'org_counts': org_counts, 'mode': 'single',
            'note': SI_NOTE}

# ── 多序列對比：指定菌種、一次比 ≤8 序列，含差異點摘要 ───────────
def _seq_compare(qs):
    org = qs.get('org', [''])[0]
    raw = qs.get('seqs', [''])[0]
    seqs = [s.strip().upper() for s in raw.split(',') if s.strip()][:8]
    if not seqs:
        return {'peptides': [], 'diffs': {}, 'org': org or 'ALL',
                'error': 'seqs 必填（英逗號分隔，最多 8 序列）'}
    c = _db()
    peps = []
    for s in seqs:
        key = amp_search.seq_key(s)
        row = _q1('SELECT seq_key, seq_display, length FROM peptides WHERE seq_key=?', (key,))
        p = {'input': s, 'seq_key': key, 'found': row is not None,
             'name': _names().get(key, '') if row else '',
             'seq_display': row['seq_display'] if row else s,
             'length': row['length'] if row else (len(s.replace('|', '')) or None)}
        pr = _props(key) if row else {}
        p.update({'mw': pr.get('molecular_weight'), 'charge': pr.get('net_charge'),
                  'pi': pr.get('isoelectric_point'), 'gravy': pr.get('gravy'),
                  'boman': pr.get('boman'), 'hphob': pr.get('hydrophobic_moment')})
        b = _seq_best_values(key, org, pr.get('molecular_weight'))
        p.update({'mic_ugml': round(b['mic'], 3) if b['mic'] else None,
                  'hc50_ugml': round(b['hc50'], 3) if b['hc50'] else None,
                  'hc50_source': hc50_source(key, b['hc50']),
                  'si': round(b['hc50'] / b['mic'], 3)
                  if (b['mic'] and b['hc50']) else None,
                  'n_mic': b['n_mic'], 'n_hc': b['n_hc']})
        peps.append(p)
    # 差異點摘要
    found = [p for p in peps if p['found']]
    missing = [p['input'] for p in peps if not p['found']]
    no_activity = [p['input'] for p in found if p['mic_ugml'] is None]

    def spread(key, fmt=True):
        vals = [p[key] for p in found if p.get(key) is not None and isinstance(p[key], (int, float))]
        if len(vals) < 2:
            return None
        hi, lo = max(vals), min(vals)
        if hi == lo:
            return None
        return {'max': round(hi, 3) if fmt else hi, 'min': round(lo, 3) if fmt else lo,
                'fold': round(hi / lo, 2) if lo else None}

    diffs = {
        'mic': spread('mic_ugml'),
        'si': spread('si'),
        'mw': spread('mw'),
        'charge': spread('charge', fmt=False),
        'pi': spread('pi'),
        'length': spread('length', fmt=False),
        'missing': missing,
        'no_activity': no_activity,
    }
    return {'peptides': peps, 'diffs': diffs, 'org': org or 'ALL',
            'org_label': org or 'ALL'}

def _fasta_lines(pid_list=None, org=''):
    c = _db()
    if pid_list:
        rows = c.execute(f"""
            SELECT p.pid, p.seq_display, p.seq_key, COALESCE(r.name, '') AS name
            FROM peptides p LEFT JOIN (
              SELECT seq_key, MIN(name) AS name FROM records
              WHERE name IS NOT NULL AND name != '' GROUP BY seq_key) r
            ON r.seq_key = p.seq_key WHERE p.pid IN ({",".join("?" * len(pid_list))})
            ORDER BY p.pid""", pid_list).fetchall()
        for r in rows:
            seq = re.sub(r'\|', '-', r['seq_display'] or '')
            yield f'>{r["pid"]} {(_names().get(r["seq_key"]) or "")[:60]}'
            yield seq
    else:
        agg = _peptide_agg(org if org not in ('', 'ALL') else '')
        for key, a in agg.items():
            r = c.execute('SELECT seq_display FROM peptides WHERE seq_key=?', (key,)).fetchone()
            if not r:
                continue
            seq = re.sub(r'\|', '-', r['seq_display'] or '')
            yield f'>{key[:24]} {(_names().get(key, ""))[:60]}'
            yield seq

def _csv_download(out, filename, content_type, text, blob=False):
    raw = text.encode('utf-8')
    out.send_response(200)
    out.send_header('Content-Type', content_type)
    disp = f"attachment; filename*={filename}"
    out.send_header('Content-Disposition',
                    f'attachment; filename="{os.path.basename(filename)}"; '
                    f"filename*=UTF-8''{urllib.parse.quote(os.path.basename(filename))}")
    out.send_header('Content-Length', str(len(raw)))
    out.end_headers()
    out.wfile.write(raw)

# ── HTTP Handler ─────────────────────────────────────────────────
class Handler(BaseHTTPRequestHandler):
    server_version = 'AMP/2.0'

    def log_message(self, *a): pass
    def log_error(self, *a): pass

    def _send(self, code, body, content_type='application/json; charset=utf-8'):
        raw = json.dumps(body, ensure_ascii=False, default=str).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True

    def _file(self, fname, ctype='text/plain; charset=utf-8'):
        fpath = os.path.join(HERE, fname)
        if not os.path.isfile(fpath):
            self._send(404, {'error': f'{fname} not found'})
            return
        with open(fpath, 'rb') as f:
            raw = f.read()
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _static(self, name):
        safe = os.path.normpath(name)
        if safe.startswith('..') or os.path.isabs(safe):
            self._send(403, {'error': 'forbidden'})
            return
        fpath = os.path.join(STATIC_DIR, safe)
        if not os.path.isfile(fpath):
            self._send(404, {'error': 'not found'})
            return
        ctype = {'html': 'text/html; charset=utf-8', 'js': 'application/javascript; charset=utf-8',
                 'css': 'text/css; charset=utf-8', 'svg': 'image/svg+xml',
                 'json': 'application/json; charset=utf-8'}.get(
                     os.path.splitext(safe)[1].lstrip('.').lower(), 'application/octet-stream')
        self._file2(fpath, ctype)

    def _file2(self, fpath, ctype):
        with open(fpath, 'rb') as f:
            raw = f.read()
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()

    def do_GET(self):
        try:
            self._route()
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True
        except Exception as e:
            _safe_print(f'[server] ERROR {self.path}: {e}')
            try:
                self._send(500, {'error': str(e), 'trace': _tb.format_exc()[-800:]})
            except Exception:
                pass

    def _route(self):
        global _analytics_cache, _stats_cache
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        # ── 靜態前端 ──
        if path in ('/', '/index.html'):
            return self._static('index.html')
        if not path.startswith('/api/'):
            return self._static(path.lstrip('/'))

        if path == '/api/health':
            self._send(200, {'ok': True, 'status': 'ok', 'ts': time.time()})
        elif path == '/api/meta':
            self._send(200, _meta())
        elif path in ('/api/stats', '/api/statistics'):
            if '/api/stats' == path:
                self._send(200, _load_stats())
            else:
                self._send(200, _statistics(qs))
        elif path == '/api/analytics':
            if _analytics_cache is None:
                _analytics_cache = _analytics()
            self._send(200, _analytics_cache)
        elif path == '/api/scatter':
            self._send(200, _scatter())
        elif path == '/api/facets':
            self._send(200, _facets(qs))
        elif path == '/api/heatmap':
            self._send(200, _heatmap(qs))
        elif path == '/api/provenance':
            rid = qs.get('rid', [''])[0]
            if not rid:
                self._send(400, {'error': 'rid required'})
                return
            r = _q1('SELECT * FROM records WHERE rid=?', (rid,))
            if r is None:
                self._send(200, {'error': f'record {rid} not found'})
                return
            prow = _q1('SELECT pid, seq_display, length FROM peptides WHERE seq_key=?',
                       (r.get('seq_key'),)) if r.get('seq_key') else None
            self._send(200, {
                'rid': rid, 'seq_key': r.get('seq_key'),
                'source_folder': r.get('source_folder'), 'source_file': r.get('source_file'),
                'reference': r.get('reference'), 'url': r.get('url'),
                'src_tag': r.get('src_tag'), 'dataset': r.get('dataset'),
                'medium': r.get('medium'), 'ph': r.get('ph'),
                'salt_type': r.get('salt_type'), 'ion_strength': r.get('ion_strength'),
                'cfu': r.get('cfu'), 'assay_group': r.get('assay_group'),
                'notes': r.get('notes'), 'dbaasp_id': r.get('dbaasp_id'),
                'synth_type': r.get('synth_type'), 'complexity': r.get('complexity'),
                'record': _record_out(r),
                'peptide': ({'pid': prow['pid'], 'seq_display': prow['seq_display'],
                             'length': prow['length']} if prow else {}),
            })
        elif path == '/api/records':
            self._send(200, _api_records(qs))
        elif path == '/api/records/export':
            _api_records_export(qs, self)
        elif path == '/api/suggest':
            self._send(200, _engine().suggest(qs.get('q', [''])[0],
                                              int(qs.get('limit', ['10'])[0] or 10)))
        elif path == '/api/peptides':
            self._send(200, _peptide_browse(qs))
        elif path == '/api/compare':
            self._send(200, _compare(qs))
        elif path == '/api/search':
            q = qs.get('q', [''])[0].strip()
            mode = qs.get('mode', ['auto'])[0]
            limit = int(qs.get('limit', ['20'])[0] or 20)
            mi = float(qs.get('min_identity', ['60'])[0] or 60)
            sim = qs.get('similar', ['1'])[0] not in ('0', 'false', '')
            seg = qs.get('segments', ['1'])[0] not in ('0', 'false', '')
            org = qs.get('org', [''])[0]
            res = _engine().search(q, mode=mode, limit=limit, min_identity=mi,
                                   include_segments=seg, include_similar=sim)
            for h in res.get('hits', []):
                if h.get('records'):
                    h['rid'] = h['records'][0]['rid']
                else:
                    h['rid'] = None
                ci = _conflict_info(h.get('seq_key'))
                h['value_conflicts'] = ci
                # 非正式 HC50 標記（附加層）：搜尋卡片顯示最佳 HC50 與來源
                cells_ = (h.get('summary') or {}).get('cells') or []
                # 摘要中的 HC 細胞本身就代表 50% 溶血（HC50）測定
                hcs = [c.get('value_num') for c in cells_
                       if c.get('org_group') == 'HC' and c.get('value_num')]
                if hcs:
                    hc_best = min(hcs)
                    h['best_hc50_ugml'] = hc_best
                    h['hc50_source'] = hc50_source(h.get('seq_key'), hc_best)
            if org and org != 'ALL' and q:
                res['org_filter'] = org
                res['hits'] = [h for h in res['hits']
                               if org in ((h.get('summary') or {}).get('orgs_present') or [])]
                if not res['hits']:
                    res['not_found'] = True
                    res['org_notice'] = {'q': q, 'org': org}
            self._send(200, res)
        elif path == '/api/record' or re.match(r'^/api/record/\d+$', path):
            m = re.match(r'^/api/record/(\d+)$', path)
            rid = m.group(1) if m else qs.get('rid', [''])[0]
            r = _engine().record(rid) if rid else None
            if r is None:
                self._send(404, {'error': f'record {rid} not found'})
            else:
                self._send(200, r)
        elif path == '/api/peptide' or re.match(r'^/api/peptide/\d+$', path):
            m = re.match(r'^/api/peptide/(\d+)$', path)
            if m:
                pid = m.group(1)
            else:
                q_ = qs.get('q', [''])[0].strip()
                row = _q1('SELECT pid AS c FROM peptides WHERE seq_key=?',
                          (amp_search.seq_key(q_),)) if q_.isalpha() else None
                pid = str(row['c']) if row else qs.get('pid', [''])[0]
            d = _engine().peptide_detail(pid) if pid else {}
            if not d:
                self._send(404, {'error': 'peptide not found'})
            else:
                self._send(200, d)
        elif path == '/api/hc50':
            d = _hc50_nuance()
            mode = qs.get('mode', ['all'])[0]
            web = d.get('web') or {}
            if mode == 'seqs':
                return self._send(200, {'available': d.get('available', False),
                                        'seqs': sorted(web.keys())})
            return self._send(200, {'available': d.get('available', False),
                                    'generated': d.get('generated'),
                                    'n_confirmed': d.get('n_confirmed'),
                                    'n_tentative': d.get('n_tentative'),
                                    'n_unconfirmed': d.get('n_unconfirmed'),
                                    'web': web,
                                    'curves': d.get('curves') or []})
        elif path == '/api/files':
            self._send(200, {'items': _q('SELECT * FROM files ORDER BY org_group, src_tag')})
        elif path == '/api/supplement':
            limit = int(qs.get('limit', ['50'])[0] or 50)
            offset = int(qs.get('offset', ['0'])[0] or 0)
            q_ = qs.get('q', [''])[0].strip()
            want = qs.get('table', [''])[0]
            sdb = _supp_db()
            if sdb is None:
                self._send(200, {'items': [], 'total': 0, 'offset': offset, 'limit': limit,
                                 'note': 'supplement.db not found'})
                return
            tables = [r[0] for r in sdb.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
            data_tables = [t for t in tables if t != 'supplement_meta']
            summary = {t: sdb.execute(f'SELECT COUNT(*) AS c FROM {t}').fetchone()[0]
                       for t in data_tables}
            table = want if want in data_tables else \
                ('value_diff_pairs' if 'value_diff_pairs' in data_tables
                 else data_tables[0] if data_tables else None)
            if table is None:
                self._send(200, {'items': [], 'total': 0, 'offset': offset, 'limit': limit,
                                 'note': 'supplement.db has no data table', 'summary': summary})
                return
            cols = [r[1] for r in sdb.execute(f'PRAGMA table_info({table})')]
            search_cols = [c for c in cols if c in
                           ('seq_key', 'seq_display', 'seq_norm', 'data_id', 'dbaasp_data_id',
                            'removed_data_id', 'dbaasp_id', 'removed_dbaasp_id', 'name',
                            'dbaasp_name', 'org_group')] or cols[:4]
            where, wparams = '', []
            if q_:
                like = f'%{q_}%'
                where = 'WHERE ' + ' OR '.join(f"{c} LIKE ?" for c in search_cols)
                wparams = [like] * len(search_cols)
            try:
                rows = sdb.execute(
                    f"SELECT * FROM {table} {where} LIMIT ? OFFSET ?",
                    wparams + [limit, offset]).fetchall()
                total = sdb.execute(
                    f'SELECT COUNT(*) AS c FROM {table} {where}', wparams).fetchone()[0]
            except sqlite3.OperationalError as e:
                self._send(500, {'error': f'supplement query: {e}',
                                  'table': table, 'cols': cols})
                return
            self._send(200, {'items': [dict(r) for r in rows], 'total': total,
                             'offset': offset, 'limit': limit,
                             'table': table, 'columns': cols, 'summary': summary,
                             'note': 'DBASSP dedup: supplement=round2 406; '
                                     'removed_records=round1 49797; value_diff_pairs=same-seq value diff'})
        elif path == '/api/supplement/conflicts':
            skey = qs.get('seq_key', [''])[0].strip()
            info = _conflict_info(skey)
            self._send(200, info or {'seq_key': skey, 'count': 0})
        elif path == '/api/si':
            self._send(200, _si_list(qs))
        elif path == '/api/seqcompare':
            self._send(200, _seq_compare(qs))
        elif path == '/api/export/matrix':
            pids = [p for p in qs.get('pid', [''])[0].split(',') if p][:200]
            eng = _engine()
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(['peptide', 'pid', 'name', 'sequence', 'length'] +
                       [f'{o}_{fam}' for o in ORG_ORDER for fam in ('MIC', 'MBC', 'IC50', 'HC50')])
            for pid in pids:
                d = eng.peptide_detail(pid)
                if not d:
                    continue
                mat = (d.get('summary') or {}).get('matrix') or {}
                cells = mat.get('cells', {})
                row = [d.get('sequence'), pid, d.get('name', ''), d.get('sequence'),
                       d.get('length')]
                for o in ORG_ORDER:
                    for fam in ('MIC', 'MBC', 'IC50', 'HC50'):
                        cell = cells.get(f'{fam}||{o}')
                        row.append((cell.get('value_display') or '')
                                   if cell else '')
                w.writerow(row)
            text = '\ufeff' + buf.getvalue()
            _csv_download(self, 'peptide_matrix.csv', 'text/csv; charset=utf-8', text)
        elif path == '/api/export/peptides':
            org = qs.get('org', ['ALL'])[0]
            agg = _peptide_agg(org if org not in ('ALL', '') else '')
            c = _db()
            keys = [k for k in agg if _q1('SELECT pid AS c FROM peptides WHERE seq_key=?', (k,))]
            pmap = {r['seq_key']: r for r in c.execute(
                'SELECT seq_key, pid, seq_display, length, n_records FROM peptides')}
            orgsets = {}
            for i in range(0, len(keys), 300):
                chunk = keys[i:i + 300]
                mark = ','.join('?' * len(chunk))
                for r in c.execute(
                        f'SELECT seq_key, GROUP_CONCAT(DISTINCT org_group) AS og '
                        f'FROM records WHERE seq_key IN ({mark}) AND org_group<>\'\' GROUP BY seq_key',
                        chunk):
                    orgsets[r['seq_key']] = ' '.join(sorted((r['og'] or '').split(',')))
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(['pid', 'name', 'sequence', 'length', 'mw', 'charge', 'pi', 'gravy',
                        'boman', 'hphob', 'si', 'best_mic_ugml', 'n_mic_records',
                        'best_hc50_ugml', 'n_hc50_records', 'n_records', 'orgs'])
            for key, a in agg.items():
                p = pmap.get(key)
                if not p:
                    continue
                pr = _props(key, p['length'])
                mic = a.get('best_mic')
                hc = a.get('best_hc50')
                si = (hc / mic) if (mic and mic > 0 and hc and hc > 0) else ''
                w.writerow([p['pid'], _names().get(key, ''), p['seq_display'], p['length'],
                            pr.get('molecular_weight'), pr.get('net_charge'),
                            pr.get('isoelectric_point'), pr.get('gravy'), pr.get('boman'),
                            pr.get('hydrophobic_moment'), si, mic, a.get('n_mic') or 0,
                            hc, a.get('n_hc50') or 0, p['n_records'], orgsets.get(key, '')])
            text = '\ufeff' + buf.getvalue()
            fn = f'peptides_{org}.csv'
            _csv_download(self, fn, 'text/csv; charset=utf-8', text)
        elif path == '/api/export/fasta':
            pid_s = qs.get('pid', [''])[0].strip()
            org = qs.get('org', [''])[0]
            if pid_s:
                lines = list(_fasta_lines([int(p) for p in pid_s.split(',') if p]))
            else:
                lines = list(_fasta_lines(None, org))
            text = '\n'.join(lines) + '\n'
            suffix = f'@{org}' if org and org != 'ALL' else ''
            _csv_download(self, f'peptides{suffix}.fasta', 'text/plain; charset=utf-8', text)
        else:
            self._send(404, {'error': 'not found'})

def main():
    global DB_PATH
    parser = argparse.ArgumentParser(description='AMP BioActivity server (full)')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--db', default=DB_PATH)
    args = parser.parse_args()

    DB_PATH = args.db
    st = _load_stats()
    _safe_print(f'AMP server starting on http://{args.host}:{args.port}/')
    _safe_print(f'  db: {DB_PATH}  records={st["total_records"]} peptides={st["total_peptides"]}')
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    _safe_print(f'  listening: http://{args.host}:{args.port}/')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        _safe_print('\nshutting down...')
        server.server_close()

if __name__ == '__main__':
    main()
