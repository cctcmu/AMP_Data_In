# -*- coding: utf-8 -*-
"""把「不是正式 HC50」的溶血紀錄隔離出來。

判定（針對 records 表）：
  A_dramp_hc50   ind_family='HC50'（DRAMP 原始 HC50 欄）→ 正式
  B_formal_50    indicator 恰為 50% Hemolysis／50% hemolysis 且 comparison='='  → 正式
  C_boundary_50  同字面 50% 但 comparison 為 >/>=/</<= 等 → 邊界值（censored），非正式
  D_near50       首個百分比落在 45–55% 但不是字面 50%（50.9%、51.72%、50.8±4.7%…）→ 非正式
  E_lysis_pct    其他百分比（15.6%、23.1%…）＝某濃度下的溶血率，不是 HC50 → 非正式
  F_no_percent   indicator 無百分比（1 筆）→ 非正式

輸出：
  <out>/09_HC50_正式清單.csv
  <out>/09_非正式HC50_隔離清單.csv
  <out>/09_hc50_isolated.db（hc50_formal / hc50_nonformal 兩表）
  <out>/09_HC50隔離摘要.md
"""
import argparse, csv, json, os, re, sqlite3, sys
from collections import Counter, defaultdict

EXACT50 = re.compile(r'^50(?:\.0+)?\s*%\s*hemolysis$', re.I)
PCT = re.compile(r'(\d+(?:\.\d+)?)\s*%')
CMP_IN_TEXT = re.compile(r'[<>≤≥≈~]')
COLS = ['rid','seq_key','indicator','value_text','value_num','unit','comparison',
        'source_file','src_tag','dataset','seq_len','ind_family','org_group','hemolysis_pct']

def classify(ind_family, indicator, comparison):
    s = (indicator or '').strip()
    cmp_ = (comparison or '=').strip()
    if ind_family == 'HC50':
        return 'A_dramp_hc50', 'DRAMP 原始 HC50 欄'
    if EXACT50.match(s):
        if cmp_ == '=':
            return 'B_formal_50', '字面 50% Hemolysis 且為等號'
        return 'C_boundary_50', '字面 50% 但有比較符（僅為界線，非實測 HC50）'
    m = PCT.search(s)
    if not m:
        if re.search(r'\d', s):
            return 'F_atypical_pct', '百分比寫法不標準（括號/省略 %）'
        return 'F_no_percent', 'indicator 無百分比'
    p = float(m.group(1))
    if abs(p - 50.0) < 1e-9:
        if cmp_ != '=' or CMP_IN_TEXT.search(s):
            return 'C_boundary_50', '標示 50%% 但帶比較符／非等號，只代表界線'
        return 'F_syntax', '比例為 50%% 但字面非「50%% Hemolysis」'
    if 45.0 <= p <= 55.0:
        return 'D_near50', '近似 50%%（%.3g%%）但非字面 50%%' % p
    return 'E_lysis_pct', '某濃度下的溶血率（%.3g%%），非 HC50' % p

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    con = sqlite3.connect(a.db); con.row_factory = sqlite3.Row
    rows = con.execute(
        "SELECT %s FROM records WHERE ind_family IN ('HC50','Hemolysis')" % ','.join(COLS)).fetchall()
    formal, nonformal, cls = [], [], Counter()
    for r in rows:
        d = dict(r)
        k, why = classify(d['ind_family'], d['indicator'], d['comparison'])
        d['hc50_class'] = k; d['reason'] = why
        cls[k] += 1
        (formal if k in ('A_dramp_hc50', 'B_formal_50') else nonformal).append(d)

    def dump(path, data):
        with open(path, 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.DictWriter(f, fieldnames=COLS + ['hc50_class', 'reason'])
            w.writeheader(); w.writerows(data)
    dump(os.path.join(a.out, '09_HC50_正式清單.csv'), formal)
    dump(os.path.join(a.out, '09_非正式HC50_隔離清單.csv'), nonformal)

    # 另存一份可分開查詢的 DB（不動主庫）
    isodb = os.path.join(a.out, '09_hc50_isolated.db')
    if os.path.exists(isodb):
        os.remove(isodb)
    oc = sqlite3.connect(isodb)
    oc.execute('CREATE TABLE hc50_formal (%s, hc50_class TEXT, reason TEXT)' % ','.join(COLS))
    oc.execute('CREATE TABLE hc50_nonformal (%s, hc50_class TEXT, reason TEXT)' % ','.join(COLS))
    for tbl, data in (('hc50_formal', formal), ('hc50_nonformal', nonformal)):
        oc.executemany('INSERT INTO %s VALUES (%s)' % (tbl, ','.join('?' * (len(COLS) + 2))),
                       [[d[c] for c in COLS] + [d['hc50_class'], d['reason']] for d in data])
    oc.commit(); oc.close()

    # 序列層面影響
    sk_formal = {d['seq_key'] for d in formal if d['seq_key']}
    sk_non = {d['seq_key'] for d in nonformal if d['seq_key']}
    only_non = sk_non - sk_formal
    # 現行程式實際會拿去當 HC50 的集合（indicator LIKE '%50%Hemolysis%'）
    code_like = {'C_boundary_50', 'B_formal_50'}
    sk_code = {d['seq_key'] for d in (formal + nonformal)
               if d['hc50_class'] in code_like and d['seq_key']}
    per = Counter(d['hc50_class'] for d in nonformal)
    md = []
    md.append('# 非正式 HC50 隔離摘要\n')
    md.append('## 分類總表（HC50 + Hemolysis 共 %d 筆）\n' % len(rows))
    md.append('| 類別 | 筆數 | 是否正式 HC50 | 說明 |')
    md.append('|---|---:|---|---|')
    NAMES = {'A_dramp_hc50': '正式（DRAMP HC50 欄）', 'B_formal_50': '正式（字面 50% 且等號）',
             'C_boundary_50': '否｜邊界值', 'D_near50': '否｜近似 50%', 'E_lysis_pct': '否｜其他溶血率',
             'F_atypical_pct': '否｜百分比寫法不標準', 'F_syntax': '否｜50%但字面不標準',
             'F_no_percent': '否｜無百分比'}
    for k in ['A_dramp_hc50', 'B_formal_50', 'C_boundary_50', 'D_near50', 'E_lysis_pct', 'F_atypical_pct', 'F_syntax', 'F_no_percent']:
        md.append('| `%s` | %d | %s | %s |' % (k, cls.get(k, 0), NAMES[k].split('（')[0], NAMES[k]))
    md.append('')
    md.append('- 正式 HC50：**%d 筆 / %d 序列**' % (len(formal), len(sk_formal)))
    md.append('- 被隔離的非正式紀錄：**%d 筆**（%d 個序列只靠這些紀錄才有「HC50」）' % (len(nonformal), len(only_non)))
    md.append('- 現行程式（`indicator LIKE \'%%50%%Hemolysis%%\'`）會把 %d 筆字面 50%% 一起當 HC50，其中 %d 筆帶比較符（C）不是實測值；受影響序列 %d 個'
              % (sum(1 for d in (formal + nonformal) if d['hc50_class'] in code_like), cls.get('C_boundary_50', 0), len(sk_code)))
    md.append('\n## 隔離原因分布\n')
    for k, v in per.most_common():
        md.append('- `%s` %d 筆' % (k, v))
    md.append('\n## 判定規則\n')
    md.append('- `A_dramp_hc50`：`ind_family="HC50"`（DRAMP_activity_long_normalized.csv 的 HC50 欄，27 筆，µM/µg/ml）。')
    md.append('- `B_formal_50`：`indicator` 恰為 `50% Hemolysis`/`50% hemolysis` 且 `comparison="="`；`value_num` 即 50% 溶血濃度。')
    md.append('- `C_boundary_50`：字面 50% 但 `comparison` 為 `>`、`>=`、`<`、`<=` 等——原始資料只給「未達/超過」界線（如 `>128`），值不是實測 HC50。')
    md.append('- `D_near50`：首個百分比 45–55% 但非字面 50（`50.9%`、`51.72%`、`50.8±4.7%`…），是某濃度的溶血率，不是 HC50。')
    md.append('- `E_lysis_pct`：其他百分比（`15.6%`、`23.1%`…），同樣是濃度→溶血率曲線上的點。')
    md.append('- `F_atypical_pct`：百分比寫法不標準（`(22±2.8)% Hemolysis`、`26.3±12.3 Hemolysis`），不是 HC50 也不能直接當曲線點。')
    md.append('- 另：`F_syntax`/`F_no_percent` 目前 0 筆（保留分類以防未來資料出現）。')
    md.append('\n## 建議\n')
    md.append('1. HC50 統計／SI／勝肽清單請只採 `A_dramp_hc50` + `B_formal_50`；`C` 只能當上下界（做區間估計，不要當點值取 min）。')
    md.append('2. `E/D/F` 可保留為「溶血曲線原始觀測」，不要與 HC50 混算。')
    md.append('3. 若要改程式：把 `indicator LIKE \'%50%Hemolysis%\'` 改成「字面 50% 且 comparison=\'=\'」，並另存 `hemolysis_curve` 表。')
    with open(os.path.join(a.out, '09_HC50隔離摘要.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(md))
    print(json.dumps({'counts': dict(cls), 'formal': len(formal), 'nonformal': len(nonformal),
                      'seq_formal': len(sk_formal), 'seq_only_nonformal': len(only_non),
                      'seq_code_like': len(sk_code),
                      'files': ['09_HC50_正式清單.csv', '09_非正式HC50_隔離清單.csv',
                                '09_hc50_isolated.db', '09_HC50隔離摘要.md']},
                     ensure_ascii=False, indent=1))

if __name__ == '__main__':
    main()
