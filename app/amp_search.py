# -*- coding: utf-8 -*-
"""
AMP 活性資料查詢核心
------------------------------------------------------------------
以 read-only SQLite 索引提供：
  * 序列 / 各類編號 / 肽名稱 的統一查詢
  * 跨菌種活性彙整（MIC / MBC / IC50 / MIC50-90 / HC50 / 溶血）
  * 近似序列比對（k-mer 候選 + Smith-Waterman 局部對齊）
"""
import os
import re
import sqlite3
import threading
import collections

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, 'data', 'amp.db')

KEY_RE = re.compile(r'[^A-Z|]')
SEG_RE = re.compile(r'[A-Z]+')
NUM_RE = re.compile(r'[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?')

ORG_ORDER = ['EC', 'PA', 'SA', 'NTM', 'MTB', 'HC']
ORG_LABEL = {
    'EC': ('Escherichia coli', '大腸桿菌'),
    'PA': ('Pseudomonas aeruginosa', '綠膿桿菌'),
    'SA': ('Staphylococcus aureus', '金黃色葡萄球菌'),
    'NTM': ('NTM', '非結核分枝桿菌'),
    'MTB': ('MTBC', '結核分枝桿菌群'),
    'HC': ('Hemolysis', '溶血性(人紅血球)'),
}
FAMILY_LABEL = {
    'MIC': 'MIC',
    'MBC': 'MBC',
    'IC50': 'IC50',
    'HC50': 'HC50',
    'Hemolysis': '溶血',
}
FAMILY_IND_ORDER = ['MIC', 'MIC50', 'MIC80', 'MIC90', 'MBC', 'MBC50',
                    'MBC90', 'MBC99', 'IC50', 'HC50', 'Hemolysis']

RECORD_FIELDS = [
    'rid', 'series_id', 'source_folder', 'source_file', 'data_id', 'name',
    'sequence', 'seq_len_text', 'activity_function', 'indicator', 'comparison',
    'value_text', 'unit', 'concentration', 'target_raw', 'organism_norm',
    'target_class', 'virus_norm', 'chem_mod', 'organism_type', 'peptide_class',
    'dbaasp_id', 'synth_type', 'complexity', 'assay_group', 'value_num_text',
    'value_min_text', 'value_max_text', 'medium', 'ph', 'salt_type',
    'ion_strength', 'cfu', 'target_desc', 'notes', 'reference', 'record_key',
    'owner_peptide_id', 'url', 'dataset', 'source_col', 'src_tag', 'org_group',
    'org_label', 'org_zh', 'seq_norm', 'seq_key', 'seq_len', 'ind_family',
    'value_num', 'value_extra', 'cmp_norm', 'hemolysis_pct',
]

FIELD_LABELS = {
    'series_id': '系列菌種編號',
    'source_folder': '來源資料夾',
    'source_file': '來源檔案',
    'data_id': '資料ID',
    'name': '名稱',
    'sequence': '序列',
    'seq_len_text': '序列長度',
    'activity_function': '活性功能',
    'indicator': '活性指標',
    'comparison': '比較',
    'value_text': '活性值',
    'unit': '單位',
    'concentration': '濃度',
    'target_raw': '目標原文',
    'organism_norm': '菌種_正規化',
    'target_class': '目標分類',
    'virus_norm': '病毒_正規化',
    'chem_mod': '化學修飾',
    'organism_type': '菌種類別',
    'peptide_class': '肽主名',
    'dbaasp_id': '肽DBAASP_ID',
    'synth_type': '合成類型',
    'complexity': '複雜度',
    'assay_group': '活性測量組',
    'value_num_text': '活性值數值',
    'value_min_text': '活性最小值',
    'value_max_text': '活性最大值',
    'medium': '培養基',
    'ph': 'pH',
    'salt_type': '鹽類型',
    'ion_strength': '離子強度',
    'cfu': 'CFU組',
    'target_desc': '目標描述',
    'notes': '備註',
    'reference': '參考文獻',
    'record_key': 'record_key',
    'owner_peptide_id': 'owner_peptide_id',
    'url': '網址',
    'dataset': '資料集',
    'source_col': '來源欄位',
    'src_tag': '來源CSV',
    'org_group': '菌種群組',
    'org_label': '菌種',
    'org_zh': '菌種(中文)',
    'seq_norm': '序列(正規化)',
    'seq_key': '序列鍵',
    'seq_len': '序列長度(實算)',
    'ind_family': '指標家族',
    'value_num': '活性值(解析)',
    'value_extra': '活性值(附加)',
    'cmp_norm': '比較(正規化)',
    'hemolysis_pct': '溶血百分比',
}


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
    return [m.group() for m in SEG_RE.finditer(norm_seq(s))]


def smith_waterman(q, s):
    """回傳 (正規化對齊分數 0-100, identity %, 覆蓋率 %)。

    動態規劃的列對應查詢序列 q、欄對應目標序列 s，
    因此 m = len(s)、n = len(q)。
    """
    if not q or not s:
        return (0.0, 0.0, 0.0)
    m, n = len(s), len(q)
    try:
        import numpy as np
        prev = np.zeros(m + 1, dtype=np.int32)
        for i in range(n):
            cur = np.zeros(m + 1, dtype=np.int32)
            qc = q[i]
            for j in range(1, m + 1):
                sc = prev[j - 1] + (2 if qc == s[j - 1] else -1)
                cur[j] = max(sc, prev[j] - 2, cur[j - 1] - 2, 0)
            prev = cur
        score = int(prev[m])
    except Exception:
        prev = [0] * (m + 1)
        for i in range(n):
            cur = [0] * (m + 1)
            for j in range(1, m + 1):
                sc = prev[j - 1] + (2 if q[i] == s[j - 1] else -1)
                cur[j] = max(sc, prev[j] - 2, cur[j - 1] - 2, 0)
            prev = cur
        score = prev[m]
    max_score = 2 * min(n, m)
    norm = (score / max_score * 100.0) if max_score else 0.0
    ident, cover = _identity(q, s)
    return (round(norm, 1), ident, cover)


def _identity(q, s):
    """序列相似度：identity = 配對字元 / 較長序列長度；coverage = 配對字元 / 查詢長度。

    以 difflib 的 matching blocks 計算，避免 LCS 把「查詢為目標子序列」誤判為 100% 相同。
    """
    import difflib
    if not q or not s:
        return (0.0, 0.0)
    sm = difflib.SequenceMatcher(None, q, s, autojunk=False)
    matched = sum(b.size for b in sm.get_matching_blocks())
    ident = matched / max(len(q), len(s)) * 100.0
    cover = matched / len(q) * 100.0
    return (round(ident, 1), round(min(cover, 100.0), 1))


class AmpSearch:
    """以唯讀 SQLite 索引為後端的 AMP 活性資料查詢引擎。

    每個 thread 使用各自的唯讀連線（threading.local），
    共用同一份資料庫檔案，避免 SQLite 併發鎖衝突。
    """

    _local = threading.local()

    def __init__(self, db_path=DB_PATH):
        self.db_path = db_path
        if not os.path.exists(db_path):
            raise FileNotFoundError(db_path)
        # 主 thread 連線用於建 meta 快取
        main_conn = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True,
                                    check_same_thread=False)
        main_conn.row_factory = sqlite3.Row
        self._main_meta = {k: v for k, v in
                           main_conn.execute('SELECT key, value FROM meta')}
        main_conn.close()
        self._db_path = db_path

    @property
    def conn(self):
        """取得當前 thread 的唯讀連線。"""
        c = getattr(AmpSearch._local, 'conn', None)
        if c is None:
            c = sqlite3.connect(f'file:{self._db_path}?mode=ro', uri=True,
                                check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute('PRAGMA query_only=ON')
            AmpSearch._local.conn = c
        return c

    @property
    def meta(self):
        """Meta 資訊（只讀一次，快取）。"""
        return self._main_meta

    # ------------------------------------------------------------------
    # 統計
    # ------------------------------------------------------------------
    def stats(self):
        """整體資料統計。"""
        c = self.conn
        total = c.execute('SELECT COUNT(*) FROM records').fetchone()[0]
        peps = c.execute('SELECT COUNT(*) FROM peptides').fetchone()[0]
        fams = {r[0]: r[1] for r in c.execute(
            'SELECT ind_family, COUNT(*) FROM records GROUP BY ind_family')}
        orgs = {r[0]: r[1] for r in c.execute(
            'SELECT org_group, COUNT(*) FROM records GROUP BY org_group')}
        srcs = {r[0]: r[1] for r in c.execute(
            'SELECT source_folder, COUNT(*) FROM records GROUP BY source_folder')}
        built = self.meta.get('built_at', '')
        return {
            'total_records': total,
            'total_peptides': peps,
            'families': fams,
            'orgs': orgs,
            'sources': srcs,
            'built_at': built,
        }

    # ------------------------------------------------------------------
    # 型態判定與各類索引查詢
    # ------------------------------------------------------------------
    def classify(self, q):
        """判斷輸入型態。"""
        u = (q or '').strip().upper()
        if re.match(r'^(EC|PA|SA|NTM|MTB)-\d{4,6}$', u):
            return 'series'
        if re.match(r'^(DBAASPS|DBAASPR|DBAASPN)_\d+$', u):
            return 'data_id'
        if re.match(r'^DBAMP_\d+$', u):
            return 'data_id'
        if re.match(r'^DRAMP\d+$', u):
            return 'data_id'
        if re.match(r'^AP\d+$', u):
            return 'data_id'
        if re.match(r'^\d+$', u):
            return 'owner_id'
        if re.match(r'^[ACDEFGHIKLMNPQRSTVWY]{2,}$', u):
            return 'sequence'
        return 'name'

    def _pids_by_id(self, value, types=('series', 'data_id', 'dbaasp', 'owner')):
        if not value:
            return []
        marks = ','.join('?' * len(types))
        rows = self.conn.execute(
            f'SELECT DISTINCT pid FROM id_index WHERE id_value=? '
            f'AND id_type IN ({marks})', [value, *types]).fetchall()
        return [r[0] for r in rows if r[0]]

    def _pids_by_name(self, value, exact=False):
        if exact:
            rows = self.conn.execute(
                "SELECT DISTINCT pid FROM id_index WHERE id_value=? "
                "AND id_type='name'", (value,)).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT DISTINCT pid FROM id_index WHERE id_type='name' "
                "AND id_value LIKE ? ORDER BY LENGTH(id_value)",
                (f'%{value}%',)).fetchall()
        return [r[0] for r in rows if r[0]]

    def _pids_by_seq_exact(self, key):
        rows = self.conn.execute(
            'SELECT pid FROM peptides WHERE seq_key=?', (key,)).fetchall()
        return [r[0] for r in rows]

    def _pids_by_seq_substring(self, key):
        rows = self.conn.execute(
            'SELECT pid FROM peptides WHERE seq_key LIKE ?',
            (f'%{key}%',)).fetchall()
        return [r[0] for r in rows]

    def _pids_by_segment(self, key):
        """含有某序列片段的多聚體（如 Dimer-K19Hc 含 KWLN...）。"""
        rows = self.conn.execute(
            'SELECT DISTINCT pid FROM peptide_segments WHERE seg_key=?',
            (key,)).fetchall()
        return [r[0] for r in rows]

    def _pids_by_fts(self, q, limit=50):
        """全文搜尋（FTS5 獨立索引）→ 依相關性還原為 pid 順序。"""
        try:
            import amp_fts
        except ImportError:
            return []
        keys, _used_and = amp_fts.search(q, limit=limit)
        if not keys:
            return []
        marks = ','.join('?' * len(keys))
        rows = self.conn.execute(
            f'SELECT pid, seq_key FROM peptides WHERE seq_key IN ({marks})',
            keys).fetchall()
        order = {k: i for i, k in enumerate(keys)}
        rows.sort(key=lambda r: order.get(r[1], 10 ** 9))
        return [r[0] for r in rows]

    def _similar_pids(self, query_key, min_identity=60.0, limit=30):
        """k-mer 候選 -> Smith-Waterman 排序。"""
        q = query_key.replace('|', '')
        if len(q) < 4:
            return []
        qkm = set(q[i:i + 3] for i in range(len(q) - 2))
        cand = collections.Counter()
        for km in qkm:
            rows = self.conn.execute(
                'SELECT pid FROM kmer_index WHERE kmer=?', (km,)).fetchall()
            for r in rows:
                cand[r[0]] += 1
        if not cand:
            return []
        rough = sorted(cand.items(), key=lambda kv: -kv[1])[:400]
        out = []
        for pid, _ in rough:
            row = self.conn.execute(
                'SELECT seq_key, seq_display, length FROM peptides WHERE pid=?',
                (pid,)).fetchone()
            if not row:
                continue
            target = row['seq_key'].replace('|', '')
            if not target:
                continue
            score, ident, cover = smith_waterman(q, target)
            if ident < min_identity or cover < min_identity:
                continue
            out.append((pid, score, ident, cover, row['seq_display'],
                        row['length']))
        out.sort(key=lambda x: (-x[2], -x[1]))
        return out[:limit]

    # ------------------------------------------------------------------
    # 主查詢流程
    # ------------------------------------------------------------------
    def search(self, q, mode='auto', limit=20, min_identity=60.0,
               include_segments=True, include_similar=True):
        """統一查詢入口：自動判斷輸入型態並依序嘗試。"""
        q = (q or '').strip()
        result = {
            'query': q,
            'query_type': self.classify(q),
            'mode': mode,
            'hits': [],
            'total_peptides': 0,
            'not_found': False,
            'notes': [],
        }
        if not q:
            result['notes'].append('查詢字串為空')
            return result

        kind = result['query_type']
        plan = []
        if mode == 'auto':
            if kind == 'series':
                plan = [
                    ('series', q.upper()),
                    ('data_id', q.upper()),
                    ('owner', q.upper()),
                    ('seq_exact', seq_key(q)),
                    ('name_exact', q.upper()),
                    ('name', q.upper()),
                ]
            elif kind in ('data_id', 'owner_id'):
                plan = [
                    ('data_id', q.upper()),
                    ('owner', q.upper()),
                    ('seq_exact', seq_key(q)),
                    ('name_exact', q.upper()),
                    ('name', q.upper()),
                ]
            elif kind == 'sequence':
                plan = [
                    ('seq_exact', seq_key(q)),
                    ('seq_sub', seq_key(q)),
                    ('segment', seq_key(q)),
                    ('data_id', q.upper()),
                    ('owner', q.upper()),
                    ('name_exact', q.upper()),
                    ('name', q.upper()),
                ]
            else:
                plan = [
                    ('name_exact', q.upper()),
                    ('data_id', q.upper()),
                    ('owner', q.upper()),
                    ('seq_exact', seq_key(q)),
                    ('seq_sub', seq_key(q)),
                    ('name', q.upper()),
                ]
        elif mode == 'fts':
            plan = []
        else:
            plan = [(mode, q.upper() if mode in
                     ('series', 'data_id', 'owner', 'name', 'name_exact')
                     else seq_key(q))]

        used = None
        for how, val in plan:
            if not val:
                continue
            pids = []
            if how == 'series':
                pids = self._pids_by_id(val, ('series',))
            elif how == 'data_id':
                pids = self._pids_by_id(val, ('data_id', 'dbaasp'))
            elif how == 'owner':
                pids = self._pids_by_id(val, ('owner',))
            elif how == 'name_exact':
                pids = self._pids_by_name(val, exact=True)
            elif how == 'name':
                pids = self._pids_by_name(val, exact=False)
            elif how == 'seq_exact':
                pids = self._pids_by_seq_exact(val)
            elif how == 'seq_sub':
                pids = self._pids_by_seq_substring(val)
            elif how == 'segment':
                pids = self._pids_by_segment(val) if include_segments else []
            if not pids:
                continue
            used = how
            result['hits'] = self._pack(pids, limit, match_type=how)
            break

        if not result['hits'] and mode in ('auto', 'fts'):
            pids = self._pids_by_fts(q, limit=limit)
            if pids:
                used = 'fts'
                result['hits'] = self._pack(pids, limit, match_type='fts')
                result['notes'].append(
                    '未找到序列／編號相符，已改以全文搜尋比對名稱、備註、'
                    '參考文獻等文字欄位')

        if not result['hits'] and include_similar and mode in ('auto', 'similar'):
            sims = self._similar_pids(seq_key(q), min_identity=min_identity,
                                      limit=limit)
            if sims:
                used = 'similar'
                result['hits'] = self._pack_similar(sims)
                result['notes'].append(
                    f'未找到完全相符資料，已改以近似序列比對'
                    f'（門檻 {min_identity:.0f}% identity）')

        if not result['hits']:
            result['not_found'] = True
            result['notes'].append(
                '查無符合資料。可嘗試：改用其他編號格式、肽名稱，'
                '或放寬近似比對門檻。')
            return result

        result['match_type'] = used
        result['total_peptides'] = len(result['hits'])
        return result

    def _pack(self, pids, limit, match_type='seq_exact'):
        hits = []
        for pid in pids[:limit]:
            hits.append(self.peptide_detail(pid, match_type=match_type))
        return hits

    def _pack_similar(self, sims):
        hits = []
        for pid, score, ident, cover, disp, length in sims:
            d = self.peptide_detail(pid, match_type='similar')
            d['match'] = {'type': 'similar', 'score': score,
                          'identity': ident, 'coverage': cover}
            d['sequence'] = disp or d['sequence']
            hits.append(d)
        return hits

    # ------------------------------------------------------------------
    # 明細
    # ------------------------------------------------------------------
    def peptide_detail(self, pid, match_type='exact'):
        """單一肽（以正規化序列為單位）的完整活性明細。"""
        c = self.conn
        prow = c.execute(
            'SELECT pid, seq_key, seq_display, length, n_records '
            'FROM peptides WHERE pid=?', (pid,)).fetchone()
        if not prow:
            return {}
        rows = c.execute(
            'SELECT * FROM records WHERE seq_key=? '
            'ORDER BY org_group, ind_family, value_num',
            (prow['seq_key'],)).fetchall()
        recs = [self._record_dict(r) for r in rows]

        names = []
        for r in recs:
            nm = (r.get('name') or '').strip()
            if not nm or nm in names:
                continue
            names.append(nm)
        urls = [r['url'] for r in recs if r.get('url')]

        seq_display = prow['seq_display'] or ''
        if not seq_display and recs:
            seq_display = recs[0].get('seq_norm') or ''

        detail = {
            'pid': pid,
            'sequence': seq_display,
            'seq_key': prow['seq_key'],
            'length': prow['length'],
            'segments': seq_segments(seq_display) if '|' in seq_display else [],
            'names': names,
            'name': names[0] if names else '',
            'n_records': prow['n_records'],
            'match': {'type': match_type},
            'summary': self._aggregate(recs),
            'records': recs,
            'urls': urls[:10],
            'dbaasp_ids': sorted({r['dbaasp_id'] for r in recs
                                  if r.get('dbaasp_id')}),
            'sources': sorted({r['source_folder'] for r in recs
                               if r.get('source_folder')}),
        }
        return detail

    def _record_dict(self, r):
        d = {k: r[k] for k in RECORD_FIELDS}
        d['value_num'] = r['value_num']
        d['value_display'] = self._value_display(d)
        return d

    @staticmethod
    def _value_display(d):
        """組合顯示字串：'≤2' / '1.8' / '>80' / '16-32' 等。

        原始 活性值 本身已含範圍或 ±SD 時直接沿用，不重複附加說明。
        """
        txt = (d.get('value_text') or '').strip()
        cmp_ = (d.get('cmp_norm') or '').strip()
        if not txt:
            conc = (d.get('concentration') or '').strip()
            return conc
        s = txt
        if cmp_ and cmp_ != '=' and not re.match(
                r'^(>=|<=|>>|<<|≥|≤|>|<|=|~)', s):
            s = f'{cmp_}{s}'
        return s

    def _aggregate(self, recs):
        """跨菌種 × 指標家族彙整。"""
        cells = collections.defaultdict(list)
        for r in recs:
            fam = r['ind_family']
            if fam == 'OTHER':
                continue
            cells[(r['org_group'], fam, r['indicator'])].append(r)

        out = []
        for (org, fam, ind), items in cells.items():
            vals = []
            for r in items:
                try:
                    v = (float(r['value_num'])
                         if r['value_num'] is not None else None)
                except (TypeError, ValueError):
                    v = None
                vals.append((v, r))
            withnum = [(v, r) for v, r in vals if v is not None]

            best = None
            if withnum:
                def sort_key(item):
                    v, r = item
                    bound = r.get('cmp_norm') in ('>', '>=')
                    return (0, v) if bound else (1, v)
                best = sorted(withnum, key=sort_key)[0]

            strains = sorted({r.get('target_raw') or r.get('organism_norm') or ''
                              for r in items
                              if r.get('target_raw') or r.get('organism_norm')})
            units = sorted({(r.get('unit') or '').strip() for r in items
                            if (r.get('unit') or '').strip()})
            best_r = best[1] if best else items[0]

            out.append({
                'org_group': org,
                'org_label': ORG_LABEL.get(org, ('', ''))[0],
                'org_zh': ORG_LABEL.get(org, ('', ''))[1],
                'family': fam,
                'indicator': ind,
                'value_display': self._value_display(best_r),
                'value_num': best[0] if best else None,
                'unit': ((best_r.get('unit') or '').strip()
                         or (units[0] if units else '')),
                'n': len(items),
                'n_with_value': len(withnum),
                'units': units,
                'strains': strains[:8],
                'n_strains': len(strains),
                'src_tag': best_r.get('src_tag'),
            })

        def okey(c):
            """排序鍵：先菌種，再指標家族，最後指標名稱。"""
            fam_rank = (FAMILY_IND_ORDER.index(c['indicator'])
                        if c['indicator'] in FAMILY_IND_ORDER else 99)
            org_rank = (ORG_ORDER.index(c['org_group'])
                        if c['org_group'] in ORG_ORDER else 99)
            return (org_rank, fam_rank, c['indicator'])

        out.sort(key=okey)

        families = []
        for c in out:
            if c['family'] not in families:
                families.append(c['family'])

        by_org = {}
        for c in out:
            by_org.setdefault(c['org_group'], 0)
            by_org[c['org_group']] += c['n']

        return {
            'cells': out,
            'matrix': self._matrix(out),
            'families': families,
            'orgs_present': sorted(
                {c['org_group'] for c in out},
                key=lambda o: ORG_ORDER.index(o) if o in ORG_ORDER else 99),
            'counts_by_org': by_org,
            'total_measurements': len(recs),
        }

    def _matrix(self, cells):
        """組出『指標(列) × 菌種(欄)』矩陣，供前端直接繪製彙整表。

        溶血類指標（0%~100% Hemolysis）合併為單一『溶血』列，
        以 50% Hemolysis 為代表值，並保留其餘測得的百分比區間。
        """
        def label_of(c):
            if c['family'] == 'Hemolysis':
                return '溶血 (50% Hemolysis)'
            return c['indicator']

        row_labels = []
        for c in cells:
            label = label_of(c)
            if label not in row_labels:
                row_labels.append(label)

        def rkey(l):
            key = l.replace('溶血 (50% Hemolysis)', 'Hemolysis')
            rank = FAMILY_IND_ORDER.index(key) if key in FAMILY_IND_ORDER else 99
            return (rank, l)

        row_labels.sort(key=rkey)

        orgs = sorted({c['org_group'] for c in cells},
                      key=lambda o: ORG_ORDER.index(o) if o in ORG_ORDER else 99)

        buckets = collections.defaultdict(list)
        for c in cells:
            buckets[(label_of(c), c['org_group'])].append(c)

        def pick(items):
            if len(items) == 1:
                return items[0]
            prim = [i for i in items if i['indicator'] == '50% Hemolysis']
            if prim:
                return prim[0]
            withv = [i for i in items if i['value_num'] is not None]
            if withv:
                return sorted(withv, key=lambda i: i['value_num'])[0]
            return items[0]

        table = {}
        for (label, org), items in buckets.items():
            best = pick(items)
            # 排除代表指標本身與 50% Hemolysis，其餘視為額外測得指標；
            # 依名稱排序後取前 6 個呈現。
            extra_inds = sorted({i['indicator'] for i in items
                                 if i['indicator'] not in ('50% Hemolysis',
                                                          best['indicator'])})
            table[f'{label}||{org}'] = {
                'value_display': best['value_display'],
                'value_num': best['value_num'],
                'unit': best['unit'],
                'n': sum(i['n'] for i in items),
                'n_strains': max(i['n_strains'] for i in items),
                'strains': best['strains'],
                'extra_indicators': list(extra_inds)[:6],
            }

        return {
            'rows': row_labels,
            'cols': orgs,
            'cells': table,
            'col_labels': {
                o: {'label': ORG_LABEL.get(o, ('', ''))[0],
                    'zh': ORG_LABEL.get(o, ('', ''))[1]}
                for o in orgs},
        }

    # ------------------------------------------------------------------
    # 輔助
    # ------------------------------------------------------------------
    def suggest(self, q, limit=12):
        """輸入建議：編號、肽名稱。

        編號/名稱索引以「前綴匹配」找出候選，再以 records.name 的
        「包含匹配」補齊其餘筆數。
        """
        q = (q or '').strip().upper()
        if not q:
            return []
        out = []
        for itype, ival in self.conn.execute(
                'SELECT id_type, id_value FROM id_index WHERE id_value LIKE ? '
                'GROUP BY id_type, id_value ORDER BY LENGTH(id_value) LIMIT ?',
                (f'{q}%', limit)).fetchall():
            out.append({'type': itype, 'value': ival})
        if len(out) < limit:
            for (nm,) in self.conn.execute(
                    'SELECT name FROM records WHERE name LIKE ? '
                    'GROUP BY name LIMIT ?', (f'%{q}%', limit)).fetchall():
                if not nm:
                    continue
                if any(o['value'] == nm for o in out):
                    continue
                out.append({'type': 'name', 'value': nm})
        return out[:limit]

    def record(self, rid):
        """單筆原始紀錄（含中文字段名稱對照）。"""
        r = self.conn.execute(
            'SELECT * FROM records WHERE rid=?', (rid,)).fetchone()
        if not r:
            return None
        d = self._record_dict(r)
        d['value_display'] = self._value_display(d)
        d['labels'] = {k: FIELD_LABELS.get(k, k) for k in RECORD_FIELDS}
        return d
