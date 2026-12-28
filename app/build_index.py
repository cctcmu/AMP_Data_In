# -*- coding: utf-8 -*-
"""
MIC BioActivity Intelligence — 索引重建工具
------------------------------------------------------------------
由原始 CSV（``指標分類/`` 內的 36 個檔案）重建 SQLite 索引 ``amp.db``。

設計原則
  * 只用 Python 標準函式庫（csv / sqlite3 / re / argparse ...）。
  * 重建結果與既有 ``amp.db`` **逐欄一致**（以 ``verify_build.py`` 驗證）。
  * 原始 CSV 唯讀，絕不改寫來源資料。

產出 schema
  files(src_tag, org_group, org_label, org_zh, n_rows)
  records(rid, ... 54 欄 ...)
  peptides(pid, seq_key, seq_display, length, n_records)
  id_index(id_type, id_value, pid, rid)
  kmer_index(kmer, pid)
  peptide_segments(seg_key, pid)
  meta(key, value)

用法
  python build_index.py --out app\\data\\amp_rebuilt.db
  python build_index.py --out app\\data\\amp_rebuilt.db --compare app\\data\\amp.db
"""
import argparse
import csv
import os
import re
import sqlite3
import sys
import time
from datetime import datetime

import activity
import peptide_props

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DATA_DIR = os.path.abspath(os.path.join(APP_DIR, os.pardir, '指標分類'))
DEFAULT_OUT = os.path.join(APP_DIR, 'data', 'amp_rebuilt.db')

# ---------------------------------------------------------------- 常數

# 檔名前綴 -> (菌種群組, 英文名, 中文名)
ORG_BY_PREFIX = (
    ('1_Escherichia_coli', 'EC', 'Escherichia coli', '大腸桿菌'),
    ('2_Pseudomonas_aeruginosa', 'PA', 'Pseudomonas aeruginosa', '綠膿桿菌'),
    ('3_Staphylococcus_aureus', 'SA', 'Staphylococcus aureus', '金黃色葡萄球菌'),
    ('4_NTM_non_tuberculous_mycobacteria', 'NTM',
     'NTM (non-tuberculous mycobacteria)', '非結核分枝桿菌'),
    ('5_MTBC_tuberculosis_complex', 'MTB',
     'MTBC (M. tuberculosis complex)', '結核分枝桿菌群'),
)
HC_SRC = 'HC_溶血.csv'
HC_ORG = ('HC', 'Hemolysis (human erythrocytes)', '溶血性（人紅血球）')

# CSV 中文表頭 -> DB 欄位名（依序 1:1 對應；HC_溶血.csv 少了「系列菌種編號」）
CSV_COLS = (
    ('系列菌種編號', 'series_id'), ('來源資料夾', 'source_folder'),
    ('來源檔案', 'source_file'), ('資料ID', 'data_id'), ('名稱', 'name'),
    ('序列', 'sequence'), ('序列長度', 'seq_len_text'), ('活性功能', 'activity_function'),
    ('活性指標', 'indicator'), ('比較', 'comparison'), ('活性值', 'value_text'),
    ('單位', 'unit'), ('濃度', 'concentration'), ('目標原文', 'target_raw'),
    ('菌種_正規化', 'organism_norm'), ('目標分類', 'target_class'),
    ('病毒_正規化', 'virus_norm'), ('化學修飾', 'chem_mod'),
    ('菌種類別', 'organism_type'), ('肽主名', 'peptide_class'),
    ('肽DBAASP_ID', 'dbaasp_id'), ('合成類型', 'synth_type'),
    ('複雜度', 'complexity'), ('活性測量組', 'assay_group'),
    ('活性值數值', 'value_num_text'), ('活性最小值', 'value_min_text'),
    ('活性最大值', 'value_max_text'), ('培養基', 'medium'), ('pH', 'ph'),
    ('鹽類型', 'salt_type'), ('離子強度', 'ion_strength'), ('CFU組', 'cfu'),
    ('目標描述', 'target_desc'), ('備註', 'notes'), ('參考文獻', 'reference'),
    ('record_key', 'record_key'), ('owner_peptide_id', 'owner_peptide_id'),
    ('url', 'url'), ('資料集', 'dataset'), ('來源欄位', 'source_col'),
)

# records 表的欄位順序（rid 之外的 53 欄）
RECORD_FIELDS = tuple(col for _, col in CSV_COLS) + (
    'src_tag', 'org_group', 'org_label', 'org_zh', 'seq_norm', 'seq_key',
    'seq_len', 'ind_family', 'value_num', 'value_extra', 'cmp_norm',
    'hemolysis_pct',
    'value_ugml', 'value_note', 'is_valid', 'is_hc50',
)

CONTROL_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]')
NUM_RE = re.compile(r'[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?')
RANGE_RE = re.compile(r'^\s*(\d*\.?\d+)\s*[-–—]\s*(\d*\.?\d+)\s*$')
PLUSMINUS_RE = re.compile(r'^\s*(\d*\.?\d+)\s*±\s*(\d*\.?\d+)\s*$')
SEG_RE = re.compile(r'[A-Z]+')
KEY_RE = re.compile(r'[^A-Z|]')
FIRST_NUM_RE = re.compile(r'\d*\.?\d+')

CMP_MAP = {'>>': '>', '<<': '<', '≥': '>=', '≤': '<=', '=>': '>=', '=<': '<='}

SCHEMA = """
CREATE TABLE files (src_tag TEXT PRIMARY KEY, org_group TEXT, org_label TEXT, org_zh TEXT, n_rows INTEGER);
CREATE TABLE records (rid INTEGER PRIMARY KEY, series_id TEXT, source_folder TEXT, source_file TEXT,
 data_id TEXT, name TEXT, sequence TEXT, seq_len_text TEXT, activity_function TEXT, indicator TEXT,
 comparison TEXT, value_text TEXT, unit TEXT, concentration TEXT, target_raw TEXT, organism_norm TEXT,
 target_class TEXT, virus_norm TEXT, chem_mod TEXT, organism_type TEXT, peptide_class TEXT, dbaasp_id TEXT,
 synth_type TEXT, complexity TEXT, assay_group TEXT, value_num_text TEXT, value_min_text TEXT,
 value_max_text TEXT, medium TEXT, ph TEXT, salt_type TEXT, ion_strength TEXT, cfu TEXT, target_desc TEXT,
 notes TEXT, reference TEXT, record_key TEXT, owner_peptide_id TEXT, url TEXT, dataset TEXT, source_col TEXT,
 src_tag TEXT, org_group TEXT, org_label TEXT, org_zh TEXT, seq_norm TEXT, seq_key TEXT, seq_len TEXT,
 ind_family TEXT, value_num TEXT, value_extra TEXT, cmp_norm TEXT, hemolysis_pct TEXT,
 value_ugml REAL, value_note TEXT, is_valid INTEGER, is_hc50 INTEGER);
CREATE TABLE peptides (pid INTEGER PRIMARY KEY, seq_key TEXT UNIQUE, seq_display TEXT, length INTEGER, n_records INTEGER);
CREATE TABLE id_index (id_type TEXT, id_value TEXT, pid INTEGER, rid INTEGER);
CREATE TABLE kmer_index (kmer TEXT, pid INTEGER);
CREATE TABLE peptide_segments (seg_key TEXT, pid INTEGER);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""

INDEXES = (
    'CREATE INDEX idx_id_type ON id_index(id_type)',
    'CREATE INDEX idx_id_value ON id_index(id_value)',
    'CREATE INDEX idx_kmer ON kmer_index(kmer)',
    'CREATE INDEX idx_seg ON peptide_segments(seg_key)',
    'CREATE INDEX idx_rec_dataid ON records(data_id)',
    'CREATE INDEX idx_rec_dbaasp ON records(dbaasp_id)',
    'CREATE INDEX idx_rec_family ON records(ind_family)',
    'CREATE INDEX idx_rec_group ON records(org_group)',
    'CREATE INDEX idx_rec_name ON records(name)',
    'CREATE INDEX idx_rec_owner ON records(owner_peptide_id)',
    'CREATE INDEX idx_rec_seqkey ON records(seq_key)',
    'CREATE INDEX idx_rec_series ON records(series_id)',
    'CREATE INDEX idx_rec_ugml ON records(ind_family, org_group, value_ugml)',
    'CREATE INDEX idx_rec_valid ON records(is_valid)',
    'CREATE INDEX idx_rec_hc50 ON records(is_hc50)',
)


# ---------------------------------------------------------------- 正規化

def norm_seq(s):
    """序列正規化：去空白、轉大寫、統特殊圓圈字母為 X。"""
    if not s:
        return ''
    s = str(s).strip().upper().replace('Ⓧ', 'X').replace('Ⓢ', 'X')
    return re.sub(r'\s+', '', s)


def seq_key(s):
    """序列比對鍵：只保留 A-Z 與 |（| 用於標示多聚體連結符）。"""
    return KEY_RE.sub('', norm_seq(s))


def seq_segments(s):
    """拆出序列中所有 A-Z 片段。"""
    return SEG_RE.findall(norm_seq(s))


def clean(raw):
    """去除控制字元；空字串視為 NULL。"""
    if raw is None:
        return None
    s = CONTROL_RE.sub('', raw).strip()
    return s or None


def classify(indicator):
    """活性指標 -> 指標家族。

    注意：``MIC50`` 內含 ``IC50`` 子字串，故 MIC/MBC 前綴必須先判斷。
    """
    if not indicator:
        return 'OTHER'
    if 'hemolysis' in indicator.lower():
        return 'Hemolysis'
    if indicator.startswith('MBC'):
        return 'MBC'
    if indicator.startswith('MIC'):
        return 'MIC'
    if 'HC50' in indicator:
        return 'HC50'
    if 'IC50' in indicator:
        return 'IC50'
    return 'OTHER'


def hemolysis_pct(indicator):
    """自溶血指標取出百分比數值。"""
    if not indicator:
        return None
    m = FIRST_NUM_RE.search(indicator)
    if not m:
        return None
    try:
        return str(float(m.group(0)))
    except ValueError:
        return None


def num_text(x):
    """把數字字串正規化成精簡表示（'3.10'->'3.1'、'1.814E6'->'1.814e+06'）。"""
    try:
        return '%g' % float(x)
    except (TypeError, ValueError):
        return None


def leading_float(text):
    """取得數值：整段可轉 float 時優先，否則取第一段數字。"""
    try:
        return float(text)
    except (TypeError, ValueError):
        pass
    m = FIRST_NUM_RE.search(text)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def parse_value(raw, csv_min, csv_max):
    """解析活性值。

    回傳 (value_text, value_min_text, value_max_text, value_num, value_extra)。

    * CSV 若已提供「活性最小值 / 活性最大值」（溶血檔會填入溶血百分比），
      則原樣採用；缺的那一端再由「活性值」推導。
    * 值為範圍 (56.2–112.4) -> min/max 兩端拆出。
    * 值為 ± (69±11) -> min 取主值，±尾巴存入 value_extra。
    * 其他 (0.01X10-6) -> min 取字串中的第一個數字。
    * value_num 一律取「活性值」本身的數值（不受最小值欄位影響）。
    """
    vt = clean(raw)
    if vt is None:
        return None, None, None, None, None

    dmin = dmax = dextra = None
    m = RANGE_RE.match(vt)
    if m:
        dmin = num_text(m.group(1))
        dmax = num_text(m.group(2))
    else:
        m = PLUSMINUS_RE.match(vt)
        if m:
            dmin = num_text(m.group(1))
            dextra = '±' + m.group(2).strip()
        else:
            dmin = num_text(vt)
            if dmin is None:
                mm = FIRST_NUM_RE.search(vt)
                if mm:
                    dmin = num_text(mm.group(0))

    vmin = clean(csv_min) if csv_min else dmin
    vmax = clean(csv_max) if csv_max else dmax

    f = leading_float(vt)
    vnum = None if f is None else str(f)
    return vt, vmin, vmax, vnum, dextra


def org_of(filename):
    """檔名 -> (org_group, org_label, org_zh)。"""
    if filename == HC_SRC:
        return HC_ORG
    for prefix, group, label, zh in ORG_BY_PREFIX:
        if filename.startswith(prefix):
            return (group, label, zh)
    return (None, None, None)


# 分子量快取（µM → µg/ml 換算用；未知殘基以平均殘基質量近似）
_MW_CACHE = {}


def _mw_of(key):
    """序列 → (分子量, 是否含未知殘基)（快取）。"""
    if key not in _MW_CACHE:
        _MW_CACHE[key] = activity.mw_for_conversion(key)
    return _MW_CACHE[key]


def ugml_of(rec):
    """活性值 → (µg/ml, note, invalid_reason)；規則集中在 activity.py。"""
    mw, partial = _mw_of(rec.get('seq_key') or '')
    ugml, note, invalid = activity.value_rows(
        rec.get('value_num'), rec.get('value_max_text'), rec.get('unit'), mw)
    if ugml is not None and partial:
        note = 'mw_partial'
    return ugml, note, invalid


def norm_id(raw):
    """編號索引值：去空白並轉大寫。"""
    if raw is None:
        return None
    s = CONTROL_RE.sub('', raw).strip().upper()
    return s or None


# ---------------------------------------------------------------- 建置

def pick_display(key, seq_counts, seq_firsts):
    """同一 seq_key 可能有多種寫法，顯示「出現最多」者；同量時取最早出現者。"""
    counts = seq_counts.get(key) or {}
    if not counts:
        return ''
    firsts = seq_firsts.get(key) or {}
    best = max(counts.items(), key=lambda kv: (kv[1], -firsts.get(kv[0], 0)))
    return best[0]


def build(data_dir, out_path, verbose=True):
    if not os.path.isdir(data_dir):
        raise SystemExit('找不到資料夾：%s' % data_dir)

    csv_files = sorted(f for f in os.listdir(data_dir) if f.lower().endswith('.csv'))
    if not csv_files:
        raise SystemExit('資料夾內沒有 CSV：%s' % data_dir)

    records = []          # list[dict]
    peptides = {}         # seq_key -> [pid, length, n_records]
    seq_counts = {}       # seq_key -> {norm_seq: 出現次數}
    seq_firsts = {}       # seq_key -> {norm_seq: 最早 rid}
    id_rows = []
    kmer_rows = []
    seg_rows = []
    file_rows = []
    fam_counts = {}
    org_counts = {}

    rid = 0
    for fname in csv_files:
        path = os.path.join(data_dir, fname)
        group, label, zh = org_of(fname)
        n_rows = 0
        with open(path, 'r', encoding='utf-8-sig', newline='') as fh:
            rd = csv.DictReader(fh)
            for row in rd:
                rec = {}
                for head, col in CSV_COLS:
                    rec[col] = clean(row.get(head))
                rid += 1
                rec['rid'] = rid
                n_rows += 1

                seq_norm = norm_seq(rec['sequence'] or '')
                if rec['sequence'] is None:
                    rec['seq_norm'] = None
                    rec['seq_key'] = None
                    rec['seq_len'] = None
                    pid = None
                else:
                    key = seq_key(rec['sequence'])
                    rec['seq_norm'] = seq_norm
                    rec['seq_key'] = key
                    rec['seq_len'] = str(len(seq_norm))
                    if key in peptides:
                        pid = peptides[key][0]
                        peptides[key][2] += 1
                    else:
                        pid = len(peptides) + 1
                        peptides[key] = [pid, len(key.replace('|', '')), 1]
                    counts = seq_counts.setdefault(key, {})
                    counts[seq_norm] = counts.get(seq_norm, 0) + 1
                    firsts = seq_firsts.setdefault(key, {})
                    firsts.setdefault(seq_norm, rid)

                vt, vmin, vmax, vnum, vextra = parse_value(
                    rec['value_text'], rec['value_min_text'], rec['value_max_text'])
                rec['value_text'] = vt
                rec['value_min_text'] = vmin
                rec['value_max_text'] = vmax
                rec['value_num'] = vnum
                rec['value_extra'] = vextra

                rec['comparison'] = clean(rec['comparison'])
                rec['cmp_norm'] = CMP_MAP.get(rec['comparison'], rec['comparison'])

                indicator = rec['indicator']
                fam = classify(indicator)
                rec['ind_family'] = fam
                rec['hemolysis_pct'] = (hemolysis_pct(indicator)
                                        if fam == 'Hemolysis' else None)
                fam_counts[fam] = fam_counts.get(fam, 0) + 1
                org_counts[group] = org_counts.get(group, 0) + 1

                # 活性值正規化：µg/ml 數值 + 有效性（0/負值不算、區間取上界…）
                ugml, note, invalid = ugml_of(rec)
                rec['value_ugml'] = ugml
                rec['value_note'] = note or invalid
                rec['is_valid'] = 1 if ugml is not None else 0
                rec['is_hc50'] = 1 if activity.is_hc50(fam, indicator) else 0

                rec['src_tag'] = fname
                rec['org_group'] = group
                rec['org_label'] = label
                rec['org_zh'] = zh
                records.append(rec)

                # 編號索引：無序列者不進肽索引，但系列編號仍建立。
                for id_type, col in (('data_id', 'data_id'), ('dbaasp', 'dbaasp_id'),
                                     ('name', 'name'), ('owner', 'owner_peptide_id')):
                    val = norm_id(rec[col])
                    if val is not None and pid is not None:
                        id_rows.append((id_type, val, pid, rid))
                ser = norm_id(rec['series_id'])
                if ser is not None:
                    id_rows.append(('series', ser, pid, rid))

                # 序列片段與 3-mer 候選索引
                if rec['sequence'] is not None:
                    for seg in seq_segments(rec['sequence']):
                        seg_rows.append((seg, pid))
                        for i in range(len(seg) - 2):
                            kmer_rows.append((seg[i:i + 3], pid))

        if n_rows:
            file_rows.append((fname, group, label, zh, n_rows))
        if verbose:
            print('  %-46s %7d 筆' % (fname, n_rows))

    # 3-mer 去重（同一 pid 內）
    kmer_rows = sorted(set(kmer_rows))

    if os.path.exists(out_path):
        os.remove(out_path)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    con = sqlite3.connect(out_path)
    try:
        con.executescript(SCHEMA)
        con.executemany('INSERT INTO files VALUES (?,?,?,?,?)', file_rows)

        cols = ','.join('?' * (len(RECORD_FIELDS) + 1))
        con.executemany(
            'INSERT INTO records (rid,%s) VALUES (%s)' % (','.join(RECORD_FIELDS), cols),
            [tuple([r['rid']] + [r[c] for c in RECORD_FIELDS]) for r in records])

        con.executemany('INSERT INTO peptides VALUES (?,?,?,?,?)',
                        [(p[0], k, pick_display(k, seq_counts, seq_firsts), p[1], p[2])
                         for k, p in peptides.items()])
        con.executemany('INSERT INTO id_index VALUES (?,?,?,?)', id_rows)
        con.executemany('INSERT INTO kmer_index VALUES (?,?)', kmer_rows)
        con.executemany('INSERT INTO peptide_segments VALUES (?,?)', seg_rows)

        meta = {
            'built_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'total_records': str(len(records)),
            'total_peptides': str(len(peptides)),
            'families': repr({k: fam_counts[k] for k in sorted(fam_counts)}),
            'orgs': repr({k: org_counts[k] for k in sorted(org_counts)}),
            'source_files': str(len(csv_files)),
            'data_dir': data_dir,
        }
        con.executemany('INSERT INTO meta VALUES (?,?)', sorted(meta.items()))
        for stmt in INDEXES:
            con.execute(stmt)
        con.commit()
        con.execute('VACUUM')
        con.commit()
    finally:
        con.close()

    if verbose:
        print()
        print('  records        : %d' % len(records))
        print('  peptides       : %d' % len(peptides))
        print('  id_index       : %d' % len(id_rows))
        print('  kmer_index     : %d' % len(kmer_rows))
        print('  peptide_segments: %d' % len(seg_rows))
        print('  source files   : %d' % len(csv_files))
        print('  output         : %s (%.1f MB)' % (out_path, os.path.getsize(out_path) / 1048576.0))
    return out_path


def main(argv=None):
    ap = argparse.ArgumentParser(description='重建 amp.db 索引')
    ap.add_argument('--data-dir', default=DEFAULT_DATA_DIR, help='原始 CSV 資料夾')
    ap.add_argument('--out', default=DEFAULT_OUT, help='輸出的 SQLite 路徑')
    ap.add_argument('--compare', default=None, help='重建後要比對的參考資料庫')
    args = ap.parse_args(argv)

    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    t0 = time.time()
    print('重建索引：來源 %s' % args.data_dir)
    build(args.data_dir, args.out)
    print('完成，耗時 %.1f 秒' % (time.time() - t0))

    if args.compare:
        import verify_build
        print()
        print('比對參考資料庫：%s' % args.compare)
        ok = verify_build.compare(args.compare, args.out)
        sys.exit(0 if ok else 1)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
