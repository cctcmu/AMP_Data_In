# -*- coding: utf-8 -*-
"""
model_features.py — 推論期特徵向量化（與 train.py 完全對齊）。

  * 特徵順序以 app/data/models/manifest.json 的 'features' 為準（57 維）：
      base 10（length/mw/charge/pi/gravy/boman/hphob/arom/n_records/n_orgs）
    + top-40 3-mer 占比（manifest['top3mer']）+ 6 菌種 one-hot + bounded
  * µM/mM/M/nM 依序列分子量換算到 µg/ml（與 train.py 同式）
  * 提供逐殘基 SHAP 歸因（3-mer SHAP 值平均分配到出現位置）
    與貪心反事實突變（逐位置換 20 氨基酸，取 logMIC 下降最大者）

用法（ml_venv）
  from model_features import MLPackage
  pkg = MLPackage()
  pkg.predict_mic_ugml('KKKK...', 'SA')
  pkg.attribute('KKKK...', 'SA')   # {global:[(feat,shap)], residues:[(pos,aa,val)]}
  pkg.mutate('KKKK...', 'SA')      # 反事實突變建議
"""
import os
import sys
import json
import math
import sqlite3
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.dirname(HERE)
sys.path.insert(0, APP_DIR)
import peptide_props

DB = os.path.join(APP_DIR, 'data', 'amp.db')
MODEL_DIR = os.path.join(APP_DIR, 'data', 'models')
AA = 'ACDEFGHIKLMNPQRSTVWY'
KMER_N = 3


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def to_ugml(value_num, unit, mw):
    """value_num(字串) + unit + 分子量 → µg/ml（與 train.py 同式）。"""
    v = _f(value_num)
    if v is None or v <= 0:
        return None
    u = (unit or '').strip().replace('µ', 'u').lower()
    if u in ('ug/ml', 'u/ml'):
        return v
    if u == 'mg/l':
        return v
    molar = {'um': 1e-6, 'mm': 1e-3, 'm': 1.0, 'nm': 1e-9}
    if u in molar:
        if not mw:
            return None
        return v * molar[u] * mw * 1000.0
    return v if v < 1000 else None


def kmer_fractions(seq):
    s = (seq or '').replace('|', '').upper()
    n = len(s)
    if n < KMER_N:
        return {}
    cnt = Counter(s[i:i + KMER_N] for i in range(n - KMER_N + 1))
    tot = sum(cnt.values())
    return {k: c / tot for k, c in cnt.items()}


class MLPackage:
    def __init__(self, model_dir=MODEL_DIR, db=DB):
        self.model_dir = model_dir
        import joblib
        self.manifest = json.load(open(
            os.path.join(model_dir, 'manifest.json'), encoding='utf-8'))
        self.model = joblib.load(os.path.join(model_dir, 'mic_lgbm_all.joblib'))
        self.cols = self.manifest['features']
        self.orgs = self.manifest['orgs_holdout'] + self.manifest['orgs_train']
        self._nrec = {}
        self._norg = {}
        con = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
        for sk, n in con.execute(
                'SELECT seq_key, COUNT(*) FROM records WHERE seq_key IS NOT NULL GROUP BY 1'):
            self._nrec[sk] = n
        for sk, n in con.execute(
                'SELECT seq_key, COUNT(DISTINCT org_group) FROM records '
                'WHERE seq_key IS NOT NULL GROUP BY 1'):
            self._norg[sk] = n
        con.close()
        self._shap = None
        self._shap_cache = {}
        self._props_cache = {}

    def _props(self, sk):
        import peptide_props
        c = self._props_cache.get(sk)
        if c is None:
            c = peptide_props.compute(sk)
            self._props_cache[sk] = c
        return c

    # ── 向量化 ─────────────────────────────────────────────────
    def vectorize(self, seq_key, org, n_records=None, n_orgs=None,
                  bounded=False):
        import numpy as np
        sk = (seq_key or '').strip()
        letters = [c for c in sk.replace('|', '').upper() if c in AA]
        pr = self._props(sk)
        kf = kmer_fractions(sk)
        mw = self._nrec.get(sk, 0) if n_records is None else n_records
        ng = self._norg.get(sk, 0) if n_orgs is None else n_orgs
        x = np.zeros(len(self.cols))
        for j, name in enumerate(self.cols):
            if name == 'length':
                x[j] = pr.get('length') or 0
            elif name == 'molecular_weight':
                x[j] = pr.get('molecular_weight') or 0
            elif name == 'net_charge':
                x[j] = pr.get('net_charge') or 0
            elif name == 'isoelectric_point':
                x[j] = pr.get('isoelectric_point') or 0
            elif name == 'gravy':
                x[j] = pr.get('gravy') or 0
            elif name == 'boman':
                x[j] = pr.get('boman') or 0
            elif name == 'hydrophobic_moment':
                x[j] = pr.get('hydrophobic_moment') or 0
            elif name == 'aromatic_count':
                x[j] = pr.get('aromatic_count') or 0
            elif name == 'n_records':
                x[j] = mw
            elif name == 'n_orgs':
                x[j] = ng
            elif name.startswith('km3_'):
                x[j] = kf.get(name[4:], 0.0)
            elif name.startswith('org_'):
                x[j] = 1.0 if name[4:] == org else 0.0
            elif name == 'bounded':
                x[j] = 1.0 if bounded else 0.0
        return x

    def predict_mic_ugml(self, seq_key, org, **kw):
        p = float(self.model.predict(
            self.vectorize(seq_key, org, **kw).reshape(1, -1))[0])
        return 10.0 ** p

    def predict_logmic(self, seq_key, org, **kw):
        return float(self.model.predict(
            self.vectorize(seq_key, org, **kw).reshape(1, -1))[0])

    # ── XAI：逐殘基歸因 ────────────────────────────────────────
    def shap_explainer(self):
        import shap
        if self._shap is None:
            self._shap = shap.TreeExplainer(self.model)
        return self._shap

    def attribute(self, seq_key, org, top_k=12):
        """回傳 {baseline_logmic, global:[{feat,shap,cat}], residues:[[pos0,aa,contrib]],
        logmic_pred, mic_pred_ugml}。
        cat: chemical/kmer＝可操作特徵，structural＝DB 元數據（bounded/n_records/…）。
        residues 僅保留 |contrib| ≥ 25% 最大絕對值（或 ≥0.005）之位置。"""
        import numpy as np
        sk = (seq_key or '').strip()
        x = self.vectorize(sk, org).reshape(1, -1)
        ex = self.shap_explainer()
        sv = np.asarray(ex.shap_values(x))
        if sv.ndim == 3:              # 多類別模型才回 3D
            sv = sv[0]
        sv = sv.reshape(-1)
        base = float(getattr(ex, 'expected_value', 0.0) or 0.0)

        CHEM = {'length', 'molecular_weight', 'net_charge', 'isoelectric_point',
                'gravy', 'boman', 'hydrophobic_moment', 'aromatic_count'}

        def cat(name):
            if name.startswith('km3_'):
                return 'kmer'
            if name in CHEM:
                return 'chemical'
            return 'structural'

        order = sorted(range(len(self.cols)), key=lambda j: -abs(float(sv[j])))
        g = []
        for j in order:
            c = self.cols[j]
            g.append({'feat': c, 'shap': round(float(sv[j]), 4), 'cat': cat(c)})
            if len(g) >= top_k:
                break

        s = sk.replace('|', '').upper()
        km = [j for j, n in enumerate(self.cols) if n.startswith('km3_')]
        pos = [0.0] * len(s)
        cnt = [0] * len(s)
        for j in km:
            v = float(sv[j])
            if v == 0:
                continue
            k3 = self.cols[j][4:]
            idx = [i for i in range(len(s) - 2) if s[i:i + 3] == k3]
            if not idx:
                continue
            share = v / len(idx)
            for i in idx:
                for p in range(3):
                    if 0 <= i + p < len(s):
                        pos[i + p] += share
                        cnt[i + p] += 1
        avg = [pos[i] / cnt[i] if cnt[i] else 0.0 for i in range(len(s))]
        max_abs = max((abs(v) for v in avg), default=0.0)
        thr = max(max_abs * 0.25, 0.005)
        residues = [[i, s[i], round(avg[i], 4)]
                    for i in range(len(s))
                    if cnt[i] and abs(avg[i]) >= thr]
        residues.sort(key=lambda t: -abs(t[2]))
        logmic = float(np.asarray(self.model.predict(x)).reshape(-1)[0])
        return {'seq_key': sk, 'org': org,
                'logmic_pred': round(logmic, 3),
                'mic_pred_ugml': round(10 ** logmic, 3),
                'baseline_logmic': round(base, 3),
                'global': g, 'residues': residues,
                'note_dir': 'SHAP 負值＝降低 logMIC＝提升活性'}

    # ── XAI：貪心反事實突變 ─────────────────────────────────────
    def mutate(self, seq_key, org, depth=3, top_candidates=3):
        """貪心：每步在「所有位置 × 20 氨基酸」中，選讓預測 logMIC 下降最大者，
        重複 depth 步。回傳 {base_seq, org, steps:[{step, from_pos, from, to, seq,
        logmic, mic_ugml, improvement_fold}]}；improvement_fold＝相對於原始序列
        的效力提升倍數（>1＝更強），並附 candidates（該步前 top 候選，含未採用者）。"""
        import numpy as np
        sk = (seq_key or '').strip()
        cur = sk
        base = float(np.asarray(self.model.predict(
            self.vectorize(sk, org).reshape(1, -1))).reshape(-1)[0])

        def predict_many(letters_seqs):
            mat = np.stack([self.vectorize(s2, org) for s2 in letters_seqs])
            return np.asarray(self.model.predict(mat)).reshape(-1)

        steps = []
        for step in range(1, depth + 1):
            letters = [c for c in cur.upper() if c in AA]
            if len(letters) < 4:
                break
            cands = []
            mut_seqs = []
            for i, aa in enumerate(letters):
                for new in AA:
                    if new == aa:
                        continue
                    ns = ''.join(letters[:i] + [new] + letters[i + 1:])
                    cands.append((i, new, ns))
                    mut_seqs.append(ns)
            if not cands:
                break
            preds = predict_many(mut_seqs)
            ranked = sorted(
                range(len(cands)), key=lambda k: (preds[k], cands[k][0]))
            top = []
            for rank, k in enumerate(ranked):
                i, new, ns = cands[k]
                lm = float(preds[k])
                top.append({
                    'from_pos': i, 'from': letters[i], 'to': new, 'seq': ns,
                    'logmic': round(lm, 3), 'mic_ugml': round(10 ** lm, 3),
                    'improvement_fold': round(10 ** (base - lm), 3),
                    'strengthens': lm < base - 1e-9,
                })
                if rank + 1 >= min(top_candidates, len(top)):
                    break
            pick = top[0]
            # 僅當真的變強才採用；否則停止（避免無效突變）
            if not pick['strengthens']:
                break
            steps.append({
                'step': step, 'from_pos': pick['from_pos'], 'from': pick['from'],
                'to': pick['to'], 'seq': pick['seq'],
                'logmic': pick['logmic'], 'mic_ugml': pick['mic_ugml'],
                'improvement_fold': pick['improvement_fold'],
                'strengthens': pick['strengthens'],
                'candidates': top,
            })
            cur = pick['seq']
        return {'base_seq': sk, 'org': org, 'base_logmic': round(base, 3),
                'base_mic_ugml': round(10 ** base, 3),
                'final_seq': cur,
                'final_logmic': (round(float(np.asarray(self.model.predict(
                    self.vectorize(cur, org).reshape(1, -1))).reshape(-1)[0]), 3)
                    if cur else None),
                'final_mic_ugml': (round(10 ** float(np.asarray(self.model.predict(
                    self.vectorize(cur, org).reshape(1, -1))).reshape(-1)[0]), 3)
                    if cur else None),
                'steps': steps,
                'note': 'improvement_fold>1 代表預測 MIC 降低（效力提升）'}


if __name__ == '__main__':
    pkg = MLPackage()
    print('cols:', len(pkg.cols), 'orgs:', pkg.orgs)
    # 示範：用一個常見帶電序列
    demo = 'KKKKRRKKKK'
    print('demo seq:', demo)
    print('pred SA:', pkg.predict_mic_ugml(demo, 'SA'))
    a = pkg.attribute(demo, 'SA')
    print('top global:', a['global'][:6])
    print('top residues:', a['residues'][:6])
    m = pkg.mutate(demo, 'SA', depth=2)
    print('mutate:', json.dumps(m, ensure_ascii=False)[:400])
