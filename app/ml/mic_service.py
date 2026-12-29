# -*- coding: utf-8 -*-
"""mic_service.py — 多菌種 MIC 深度模型推論服務（給 ml_server 呼叫）

模型本體（約 1.1 GB）不進 EXE，放在外掛資料夾 `mic_models/`；搜尋順序：
  1. 環境變數 AMP_MIC_MODELS（啟動器會在 EXE 同目錄 / 部署根目錄找到時設定）
  2. <部署根>/mic_models（%LOCALAPPDATA%\\AMP_Data_In\\mic_models）
  3. <版本目錄>/mic_models（EXE 內解壓後的同層）
  4. <專案根>/mic_models（原始碼模式）
提供端點：
  GET  /api/mic/status   模型是否可用、菌種清單、單位與限制
  POST /api/mic/predict  {sequences: [...], species: [...]} → 每條序列 x 每個菌種的預測
"""
import csv
import io
import json
import os
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))      # .../app/ml
APP_DIR = os.path.dirname(HERE)                        # .../app
VERSION_DIR = os.path.dirname(APP_DIR)                 # .../<version> 或專案根

# 模型 → 前端用菌種鍵（法規／資料庫慣用）
MODEL_TO_UI = {
    'NTM': 'NTM', 'MTBC': 'MTB',
    'Ecoli': 'EC', 'Saureus': 'SA', 'Paeruginosa': 'PA',
}
UI_TO_MODEL = {v: k for k, v in MODEL_TO_UI.items()}
UI_LABEL = {
    'NTM': 'NTM 非結核分枝桿菌', 'MTB': 'MTB 結核分枝桿菌群',
    'EC': 'EC 大腸桿菌', 'SA': 'SA 金黃葡萄球菌', 'PA': 'PA 綠膿桿菌',
}
# 每個菌種的輸出單位與說明（與 mic_models/species_registry.json 一致）
SPECIES_INFO = {
    'NTM': {'model': 'AMP_MIC_INFERENCE_DEPLOY / Shared RF（classic_m3 + ESM-2 CLS）', 'unit': 'µg/ml',
            'log_col': 'pred_log10_ugml', 'value_col': 'pred_ugml',
            'length_limit': None, 'action_col': 'final_action'},
    'MTB': {'model': 'AMP_MIC_INFERENCE_DEPLOY / Shared RF（classic_m3 + ESM-2 CLS）', 'unit': 'µg/ml',
            'log_col': 'pred_log10_ugml', 'value_col': 'pred_ugml',
            'length_limit': None, 'action_col': 'final_action'},
    'EC': {'model': 'AMP_MIC_INFERENCE_DEPLOY / AMP-Designer legacy GPT-2', 'unit': 'µM',
           'log_col': 'pred_log10_uM', 'value_col': 'pred_uM',
           'length_limit': None, 'legacy_window': 32, 'action_col': 'status'},
    'SA': {'model': 'AMP_MIC_INFERENCE_DEPLOY / AMP-Designer legacy GPT-2', 'unit': 'µM',
           'log_col': 'pred_log10_uM', 'value_col': 'pred_uM',
           'length_limit': None, 'legacy_window': 32, 'action_col': 'status'},
    'PA': {'model': 'AMP_MIC_INFERENCE_DEPLOY / AMP-Designer legacy GPT-2', 'unit': 'µM',
           'log_col': 'pred_log10_uM', 'value_col': 'pred_uM',
           'length_limit': None, 'legacy_window': 32, 'action_col': 'status'},
}
# legacy GPT-2 只訓練到 32 aa。>32 aa 的序列改用 32-aa 重疊切片（步長 16）分別預測，
# 再取 log10 平均換算；切片都在模型訓練長度內，不需外推 positional embedding。
LEGACY_WINDOW = 32
LEGACY_STRIDE = 16
LEGACY_UI = ('EC', 'SA', 'PA')

# 模型包資訊（與 mic_models/species_registry.json、AGENT_OPERATION_MANUAL.md 一致）
BUNDLE = 'AMP_MIC_INFERENCE_DEPLOY'
MANUAL_VERSION = 'SPECIES-PREDICT-v1.0'
MODES = [
    {'key': 'shared_rf_mic',
     'label': 'Shared RF（classic_m3 + ESM-2 CLS）',
     'model_family': 'shared_rf_mic',
     'species': ['NTM', 'MTB'], 'unit': 'µg/ml',
     'length_limit': None, 'esm2_truncation_tokens': 64,
     'note': '741 維特徵（classic_m3 261 + ESM-2 CLS 480）；tree_std 超閾值時 final_action=ABSTAIN_TREE_STD_HIGH'},
    {'key': 'amp_designer_legacy_gpt2',
     'label': 'AMP-Designer legacy GPT-2',
     'model_family': 'AMP-Designer',
     'species': ['EC', 'SA', 'PA'], 'unit': 'µM',
     'length_limit': LEGACY_WINDOW, 'window': LEGACY_WINDOW, 'stride': LEGACY_STRIDE,
     'note': '原 AMP-Designer 舊 GPT-2 回歸模型（只訓練到 32 aa）；> 32 aa 以 32-aa 重疊切片平均'},
]

_LOCK = threading.RLock()
_STATE = {'ready': None, 'error': '', 'dir': '', 'mod': None}


def find_models_dir():
    """回傳可用的 mic_models 目錄（找不到回空字串）。"""
    cands = []
    env = (os.environ.get('AMP_MIC_MODELS') or '').strip()
    if env:
        cands.append(env)
    cands.append(os.path.join(os.path.dirname(VERSION_DIR), 'mic_models'))  # %LOCALAPPDATA%\AMP_Data_In\mic_models
    cands.append(os.path.join(VERSION_DIR, 'mic_models'))
    cands.append(os.path.join(os.path.dirname(os.path.dirname(APP_DIR)), 'mic_models'))
    for c in cands:
        if c and os.path.isfile(os.path.join(c, 'predict_by_species.py')):
            return os.path.abspath(c)
    return ''


def status():
    d = find_models_dir()
    have = bool(d)
    return {
        'ok': have,
        'models_dir': d,
        'hint': '' if have else
                '找不到 mic_models/。請把模型資料夾放到 %LOCALAPPDATA%\\AMP_Data_In\\mic_models '
                '或設定環境變數 AMP_MIC_MODELS。',
        'bundle': BUNDLE,
        'manual_version': MANUAL_VERSION,
        'modes': MODES,
        'device': _device(),
        'species': [{'key': k, 'label': UI_LABEL[k], 'unit': SPECIES_INFO[k]['unit'],
                     'length_limit': SPECIES_INFO[k]['length_limit'],
                     'model': SPECIES_INFO[k]['model'],
                     'family': _family(k),
                     'method': ('32-aa 重疊切片平均' if SPECIES_INFO[k].get('legacy_window')
                                else '完整序列（ESM-2 特徵截斷 64 token）'),
                     'available': have} for k in ('NTM', 'MTB', 'EC', 'SA', 'PA')],
        'error': _STATE['error'],
    }


def _family(ui):
    return 'amp_designer_legacy_gpt2' if ui in LEGACY_UI else 'shared_rf_mic'


def _device():
    try:
        import torch
        return 'cuda' if torch.cuda.is_available() else 'cpu'
    except Exception:
        return 'cpu'


def _load_module():
    """惰性載入 predict_by_species（第一次會載 ESM-2 / GPT-2，數秒~數十秒）。"""
    if _STATE['mod'] is not None:
        return _STATE['mod']
    with _LOCK:
        if _STATE['mod'] is not None:
            return _STATE['mod']
        d = find_models_dir()
        if not d:
            raise RuntimeError('找不到 mic_models/ 模型資料夾')
        if d not in sys.path:
            sys.path.insert(0, d)
        os.environ.setdefault('HF_HUB_OFFLINE', '1')
        os.environ.setdefault('TRANSFORMERS_OFFLINE', '1')
        import predict_by_species as pbs     # noqa: E402（重：torch / transformers）
        _STATE['mod'] = pbs
        _STATE['dir'] = d
        return pbs


def _norm_seq(s):
    s = ''.join(ch for ch in str(s or '').upper() if ch.isalpha())
    return s


def predict(sequences, species=None, names=None, device='cpu'):
    """sequences: list[str]；species: list[UI key]；回傳 dict（含 warnings）。

    舊模型（EC/SA/PA GPT-2）只訓練到 32 aa；較長序列改以 32-aa 重疊切片
    （步長 16）分別預測，再取 log10 平均換算 µM，不再跳過。
    """
    seqs = [_norm_seq(s) for s in (sequences or [])]
    seqs = [s for s in seqs if s]
    if not seqs:
        raise ValueError('沒有可用的序列（只接受 A-Z 字母，長度 > 0）')
    if len(seqs) > 50:
        raise ValueError('單次最多 50 條序列，請分批執行')
    keys = [k for k in (species or UI_LABEL.keys()) if k in UI_TO_MODEL]
    if not keys:
        raise ValueError('請至少勾選一個菌種')
    models = [UI_TO_MODEL[k] for k in keys]
    has_legacy = any(k in LEGACY_UI for k in keys)
    t0 = time.time()

    # 組出要餵給模型的所有列：原始序列（索引 0..n-1）＋長序列的 legacy 切片。
    feed = []
    win_src = {}          # feed 索引 -> 原始序列索引（僅切片列）
    for i, s in enumerate(seqs):
        feed.append((names[i] if names and i < len(names) and names[i] else 'seq%d' % (i + 1), s))
    if has_legacy:
        for i, s in enumerate(seqs):
            if len(s) <= LEGACY_WINDOW:
                continue
            starts = list(range(0, len(s) - LEGACY_WINDOW + 1, LEGACY_STRIDE))
            if starts[-1] + LEGACY_WINDOW < len(s):
                starts.append(len(s) - LEGACY_WINDOW)
            for j, st in enumerate(starts):
                win_src[len(feed)] = i
                feed.append(('__ampwin_%d_%d' % (i, j), s[st:st + LEGACY_WINDOW]))

    t_load = time.time()
    with _LOCK:
        pbs = _load_module()
        t_infer = time.time()
        # 注意：Windows 沙箱下在 %TEMP% 新建子目錄會 Permission denied，改用 app/data 下的固定工作目錄
        workdir = os.environ.get('AMP_MIC_WORKDIR') or os.path.join(APP_DIR, 'data', 'mic_tmp')
        os.makedirs(workdir, exist_ok=True)
        tag = '%d_%d' % (os.getpid(), int(time.time() * 1000) % 100000)
        inp = os.path.join(workdir, 'in_%s.csv' % tag)
        out = os.path.join(workdir, 'out_%s.csv' % tag)
        try:
            with io.open(inp, 'w', encoding='utf-8', newline='') as f:
                w = csv.writer(f)
                w.writerow(['name', 'sequence'])
                for nm, sq in feed:
                    w.writerow([nm, sq])
            pbs.run_by_species(input_csv=inp, out_csv=out, species_spec=','.join(models),
                               device=device, use_cache=True)
            with io.open(out, encoding='utf-8-sig') as f:
                rows = list(csv.DictReader(f))
        finally:
            for pth in (inp, out):
                try:
                    os.remove(pth)
                except OSError:
                    pass
    if len(rows) != len(feed):
        raise RuntimeError('模型輸出列數不符（%d != %d）' % (len(rows), len(feed)))

    def _num(v):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return None
        return v if v == v else None

    out_rows = []
    for i, s in enumerate(seqs):
        r = rows[i]
        item = {'name': feed[i][0], 'sequence': s, 'length': len(s), 'preds': {}}
        for ui in keys:
            m = UI_TO_MODEL[ui]
            info = SPECIES_INFO[ui]
            v = _num(r.get('%s_%s' % (m, info['value_col'])))
            lg = _num(r.get('%s_%s' % (m, info['log_col'])))
            act = r.get('%s_%s' % (m, info['action_col'])) or ''
            method = ''
            if ui in LEGACY_UI and len(s) > LEGACY_WINDOW:
                # 32-aa 切片：從各切片的 log10 值取平均，再換算回 µM
                win_idx = [wi for wi, src in win_src.items() if src == i]
                lgs = []
                for wi in win_idx:
                    wv = _num(rows[wi].get('%s_%s' % (m, info['log_col'])))
                    if wv is not None:
                        lgs.append(wv)
                if lgs:
                    lg = sum(lgs) / len(lgs)
                    v = float(10.0 ** lg)
                    act = 'ok'
                    method = 'window_mean_%daa_n%d' % (LEGACY_WINDOW, len(lgs))
                else:
                    v, lg, act = None, None, act or 'window_failed'
            item['preds'][ui] = {'value': v, 'log10': lg, 'unit': info['unit'],
                                 'action': act, 'available': v is not None}
            if method:
                item['preds'][ui]['method'] = method
        out_rows.append(item)

    warnings = []
    for ui in keys:
        if ui in LEGACY_UI:
            n_long = sum(1 for it in out_rows
                         if it['length'] > LEGACY_WINDOW and it['preds'][ui]['value'] is not None)
            if n_long:
                warnings.append('%s（%s）%d 條序列 > %d aa：已用 %d-aa 重疊切片平均預測（僅供參考）。'
                                % (ui, UI_LABEL[ui], n_long, LEGACY_WINDOW, LEGACY_WINDOW))
    t_end = time.time()
    legacy_summary = {}
    action_counts = {}
    for ui in keys:
        m = UI_TO_MODEL[ui]
        acts = {}
        for it in out_rows:
            pr = it['preds'][ui]
            a = pr.get('action') or 'unavailable'
            acts[a] = acts.get(a, 0) + 1
        if ui in LEGACY_UI:
            legacy_summary[m] = {
                'predicted': sum(1 for it in out_rows if it['preds'][ui]['value'] is not None),
                'skipped': sum(1 for it in out_rows if it['preds'][ui]['value'] is None),
                'windowed': sum(1 for it in out_rows
                                if (it['preds'][ui].get('method') or '').startswith('window_mean')),
            }
        action_counts[m] = acts
    timing = {
        'load_sec': round(t_infer - t_load, 1),
        'infer_sec': round(t_end - t_infer, 1),
        'total_sec': round(t_end - t0, 1),
        'feed_rows': len(feed),
        'window_rows': len(win_src),
    }
    meta = {
        'bundle': BUNDLE,
        'manual_version': MANUAL_VERSION,
        'input_rows': len(seqs),
        'species_selected': keys,
        'units': {k: SPECIES_INFO[k]['unit'] for k in keys},
        'methods': {k: ('window_mean_%daa' % LEGACY_WINDOW if k in LEGACY_UI
                        else 'shared_rf_full_length') for k in keys},
        'device': device,
        'legacy_summary': legacy_summary,
        'action_counts': action_counts,
        'output_columns': sorted(rows[0].keys()) if rows else [],
    }
    return {
        'ok': True,
        'rows': out_rows,
        'species': [{'key': k, 'unit': SPECIES_INFO[k]['unit'],
                     'family': _family(k),
                     'model': SPECIES_INFO[k]['model'],
                     'method': ('32-aa 重疊切片平均' if k in LEGACY_UI
                                else '完整序列（ESM-2 特徵截斷 64 token）')} for k in keys],
        'elapsed_sec': round(time.time() - t0, 1),
        'timing': timing,
        'meta': meta,
        'warnings': warnings,
        'models_dir': _STATE['dir'],
        'note': 'NTM/MTBC 為 µg/ml（log10 空間迴歸後換算）；EC/SA/PA 為 µM。'
                'EC/SA/PA 序列 > 32 aa 時以 32-aa 重疊切片平均後換算。',
    }
