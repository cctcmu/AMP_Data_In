# -*- coding: utf-8 -*-
"""amp_search.py 與原始 amp_search.cpython-314.pyc 的等價性差異測試。

以 .pyc 作為 oracle（真值來源），對隨機抽樣的查詢語料比對輸出是否完全一致。
"""
import sys, os, json, random, importlib.util, sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.stdout.reconfigure(encoding='utf-8')

import amp_search as CAND  # 候選：新的可讀原始碼

# 真值必須從「保留在 __pycache__ 之外」的原始 .pyc 載入。
# 理由：Python 匯入 amp_search.py 時會把 __pycache__/amp_search.cpython-3xx.pyc
# 覆寫成新原始碼的位元組，若從 __pycache__ 讀取會變成「自己跟自己比」。
ORACLE = os.path.join(HERE, 'amp_search.pyc')
if not os.path.exists(ORACLE):
    sys.exit('[X] 找不到原始 oracle：' + ORACLE +
             '\n    請從備份還原 amp_search.pyc 後再執行本測試。')

# 驗證 oracle 仍是「原始版本」（大小 36617 bytes / 2026-10-29 18:02:24 建置）
_sz = os.path.getsize(ORACLE)
if _sz != 36617:
    sys.exit(f'[X] oracle 檔案大小異常（{_sz} bytes，預期 36617 bytes）— '
             f'可能已被覆寫，本測試結果不可信。')

loader = importlib.util.spec_from_file_location('amp_search_ref', ORACLE)
REF = importlib.util.module_from_spec(loader)
loader.loader.exec_module(REF)

print(f'候選: {CAND.__file__}')
print(f'真值: {ORACLE}  ({_sz} bytes, 已驗證為原始版本)')
print()

# ----------------------------------------------------------------------
# 正規化：把 set 衍生欄位轉成排序清單，避免雜湊順序造成假差異
# ----------------------------------------------------------------------
def norm(obj):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == 'extra_indicators' and isinstance(v, list):
                out[k] = sorted(v)
            else:
                out[k] = norm(v)
        return out
    if isinstance(obj, list):
        return [norm(x) for x in obj]
    return obj


def canon(obj):
    return json.dumps(norm(obj), ensure_ascii=False, sort_keys=True, default=str)


fails = []
checks = 0
errors = []          # 例外一律視為失敗（即使兩邊拋同一種例外）


def cmp(label, fn_ref, fn_cand):
    global checks
    checks += 1
    try:
        a = canon(fn_ref())
        a_err = None
    except Exception as e:
        a = f'__ERR__{type(e).__name__}: {e}'
        a_err = f'{type(e).__name__}: {e}'
    try:
        b = canon(fn_cand())
        b_err = None
    except Exception as e:
        b = f'__ERR__{type(e).__name__}: {e}'
        b_err = f'{type(e).__name__}: {e}'

    if a_err or b_err:
        errors.append((label, a_err, b_err))
        print(f'  [EXC ] {label}\n'
              f'     ref  -> {a_err}\n     cand -> {b_err}')
        return False

    if a != b:
        fails.append((label, a, b))
        print(f'  [DIFF] {label}')
        if len(fails) <= 6:
            # 顯示第一處差異
            for i in range(min(len(a), len(b))):
                if a[i] != b[i]:
                    print(f'     ref : ...{a[max(0,i-90):i+120]}')
                    print(f'     cand: ...{b[max(0,i-90):i+120]}')
                    break
            else:
                print(f'     len ref={len(a)} cand={len(b)}')
                print(f'     ref tail : {a[-200:]}')
                print(f'     cand tail: {b[-200:]}')
    return a == b


# ----------------------------------------------------------------------
# 1. 純函式層
# ----------------------------------------------------------------------
print('== 1. 純函式 ==')
seqs = ['', None, 'A', 'ab cd', 'AKKFAKKFAKKFAKKFAKKFAKKF',
        '(RRWQWR)2-K-(Ahx)', 'AAA-K-(Ahx)-BBB', 'xxⓍyy', 'ppⓈqq',
        'AGTSLVKFFSSKMNK', 'AKKFAKKFAKKFAKKFAKKF', 'K19Hc', '  AAA  ']
for s in seqs:
    cmp(f'norm_seq({s!r})', lambda s=s: REF.norm_seq(s), lambda s=s: CAND.norm_seq(s))
    cmp(f'seq_key({s!r})', lambda s=s: REF.seq_key(s), lambda s=s: CAND.seq_key(s))
    cmp(f'seq_segments({s!r})', lambda s=s: REF.seq_segments(s), lambda s=s: CAND.seq_segments(s))

pairs = [('AKKFAKKFAKKFAKKFAKKFAKKF', 'AKKFAKKFAKKFAKKFAKKF'),
         ('ABCDEF', 'ABCDEF'), ('ABCDEF', 'XYZ'), ('AAA', 'AAAAAA'),
         ('', 'ABC'), ('KWLNALLHHGLNCAKGVLA', 'KWLNALLHHGLNCAKGVLA'),
         ('AKKFAKKFAKKFAKKFAKKF', 'FAKKFAKKFAKKFAKKFAKKFAKK'),
         ('ABCD', 'DCBA'), ('MELKE', 'MELK')]
for q, s in pairs:
    cmp(f'smith_waterman({q!r},{s!r})',
        lambda q=q, s=s: REF.smith_waterman(q, s),
        lambda q=q, s=s: CAND.smith_waterman(q, s))
    cmp(f'_identity({q!r},{s!r})',
        lambda q=q, s=s: REF._identity(q, s),
        lambda q=q, s=s: CAND._identity(q, s))

# ----------------------------------------------------------------------
# 2. 常數與型態判定
# ----------------------------------------------------------------------
print('== 2. 常數 ==')
for k in ['ORG_ORDER', 'ORG_LABEL', 'FAMILY_LABEL', 'FAMILY_IND_ORDER',
          'RECORD_FIELDS', 'FIELD_LABELS']:
    cmp(f'const {k}', lambda k=k: getattr(REF, k), lambda k=k: getattr(CAND, k))
cmp('KEY_RE', lambda: REF.KEY_RE.pattern, lambda: CAND.KEY_RE.pattern)
cmp('SEG_RE', lambda: REF.SEG_RE.pattern, lambda: CAND.SEG_RE.pattern)
cmp('NUM_RE', lambda: REF.NUM_RE.pattern, lambda: CAND.NUM_RE.pattern)

print('== 3. classify ==')
DB = os.path.join(HERE, 'data', 'amp.db')
ref, cand = REF.AmpSearch(db_path=DB), CAND.AmpSearch(db_path=DB)
for q in ['', 'ec-000015', 'EC-000015', 'DBAASPS_1293', 'dbamp_23177',
          'DRAMP20865', 'AP123', '1293', 'AKKFAKKF', 'CATH-1', 'random text',
          'NTM-000001', 'MTB-000010', 'PA-000005', 'SA-000010', None, '  ']:
    cmp(f'classify({q!r})', lambda q=q: ref.classify(q),
        lambda q=q: cand.classify(q))

# ----------------------------------------------------------------------
# 4. stats / suggest
# ----------------------------------------------------------------------
print('== 4. stats / suggest ==')
cmp('stats()', lambda: ref.stats(), lambda: cand.stats())
for q in ['CATH', 'DBAASP', 'EC-', 'DRAMP', 'dbAMP', 'zzz', '', 'ADAMP']:
    cmp(f'suggest({q!r})', lambda q=q: ref.suggest(q), lambda q=q: cand.suggest(q))
    cmp(f'suggest({q!r}, 5)', lambda q=q: ref.suggest(q, 5), lambda q=q: cand.suggest(q, 5))

# ----------------------------------------------------------------------
# 5. 從資料庫抽樣真實查詢語料
# ----------------------------------------------------------------------
print('== 5. 真實查詢語料 ==')
conn = sqlite3.connect(os.path.join(HERE, 'data', 'amp.db'))
conn.row_factory = sqlite3.Row
rnd = random.Random(20261029)

data_ids = [r[0] for r in conn.execute(
    "SELECT data_id FROM records WHERE data_id IS NOT NULL AND data_id<>'' "
    "GROUP BY data_id ORDER BY RANDOM() LIMIT 40")]
series = [r[0] for r in conn.execute(
    "SELECT series_id FROM records WHERE series_id IS NOT NULL "
    "GROUP BY series_id ORDER BY RANDOM() LIMIT 25")]
names = [r[0] for r in conn.execute(
    "SELECT name FROM records WHERE name IS NOT NULL AND name<>'' "
    "GROUP BY name ORDER BY RANDOM() LIMIT 30")]
seqs_db = [r[0] for r in conn.execute(
    "SELECT seq_display FROM peptides WHERE length(seq_display)>6 "
    "ORDER BY RANDOM() LIMIT 30")]
owners = [r[0] for r in conn.execute(
    "SELECT owner_peptide_id FROM records WHERE owner_peptide_id IS NOT NULL "
    "GROUP BY owner_peptide_id ORDER BY RANDOM() LIMIT 20")]

corpus = []
for x in data_ids + series + names + owners:
    corpus.append(x)
for x in seqs_db:
    corpus.append(x)
    corpus.append(x[:max(4, len(x) // 2)])
corpus += ['AKKFAKKFAKKFAKKFAKKFAKKF', 'ZZZZNOTAPEPTIDE', 'CATH-1', 'AA',
           'A', 'Dimer-K19Hc', 'RRWQWR', '(RRWQWR)2']

modes = ['auto', 'series', 'data_id', 'owner', 'name', 'name_exact',
         'seq_exact', 'seq_sub', 'segment', 'similar']
n = 0
for q in corpus:
    for mode in (['auto'] if n % 3 else
                 ['auto', 'series', 'data_id', 'name', 'similar']):
        cmp(f'search({q!r}, mode={mode})',
            lambda q=q, mode=mode: ref.search(q, mode=mode, limit=5),
            lambda q=q, mode=mode: cand.search(q, mode=mode, limit=5))
        n += 1

# 近似比對 / 門檻 / limit 變化
for q in ['AKKFAKKFAKKFAKKFAKKFAKKF', 'AKKFAKKFAKKFAKKFAKKF', 'KWLNALLHHGLNCAKGVLA',
          'AAAALSRAALRAAVA', 'AAAAAAAAAAGIGKFLHSAKKFGKAFVGEIMNS']:
    for mi in (30.0, 60.0, 85.0):
        cmp(f'search(similar {q!r}, mi={mi})',
            lambda q=q, mi=mi: ref.search(q, limit=4, min_identity=mi),
            lambda q=q, mi=mi: cand.search(q, limit=4, min_identity=mi))

# ----------------------------------------------------------------------
# 6. peptide_detail / record
# ----------------------------------------------------------------------
print('== 6. 明細 ==')
pids = [r[0] for r in conn.execute('SELECT pid FROM peptides ORDER BY RANDOM() LIMIT 60')]
for pid in pids:
    cmp(f'peptide_detail({pid})',
        lambda pid=pid: ref.peptide_detail(pid),
        lambda pid=pid: cand.peptide_detail(pid))
rids = [r[0] for r in conn.execute('SELECT rid FROM records ORDER BY RANDOM() LIMIT 120')]
for rid in rids:
    cmp(f'record({rid})',
        lambda rid=rid: ref.record(rid),
        lambda rid=rid: cand.record(rid))

print()
print('=' * 70)
print(f'比對項目: {checks}   差異: {len(fails)}   例外: {len(errors)}')
if fails:
    print('差異明細（前 20 筆）:')
    for label, a, b in fails[:20]:
        print(f'  - {label}')
if errors:
    print('例外明細（前 20 筆）:')
    for label, a, b in errors[:20]:
        print(f'  - {label}: ref={a} cand={b}')
if fails or errors:
    sys.exit(1)
print('結果: 完全等價 ✅')
