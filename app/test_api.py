# -*- coding: utf-8 -*-
"""逐支驗證 API 端點：狀態碼、耗時、回應大小、關鍵欄位。"""
import sys, json, time, urllib.request, urllib.parse
sys.stdout.reconfigure(encoding='utf-8')

BASE = 'http://127.0.0.1:8765'


def probe(name, path, expect_keys=(), show=None):
    url = BASE + path
    t0 = time.time()
    try:
        with urllib.request.urlopen(url, timeout=120) as r:
            body = r.read()
            code = r.status
    except Exception as e:
        print(f'{name:<30} FAIL  {type(e).__name__}: {e}')
        return None
    dt = (time.time() - t0) * 1000
    try:
        data = json.loads(body.decode('utf-8'))
    except Exception:
        print(f'{name:<30} {dt:7.0f}ms  HTTP {code}  {len(body)} bytes  (non-JSON)')
        return body
    missing = [k for k in expect_keys if k not in data]
    flag = 'OK ' if not missing else f'MISSING {missing}'
    print(f'{name:<30} {dt:7.0f}ms  HTTP {code}  {len(body):>9} bytes  {flag}')
    if show:
        for k in show:
            v = data.get(k)
            s = json.dumps(v, ensure_ascii=False, default=str)
            print(f'      {k}: {s[:300]}')
    return data


print('=' * 88)
print('API 端點驗證')
print('=' * 88)

probe('health', '/api/health', ['ok'], ['ok'])
probe('meta', '/api/meta', ['stats', 'org_labels', 'field_labels', 'files'])
probe('stats', '/api/stats', ['total_records', 'total_peptides', 'families'],
      ['total_records', 'total_peptides', 'built_at'])
probe('facets', '/api/facets', ['orgs', 'families', 'indicators', 'units'])
probe('analytics', '/api/analytics',
      ['orgs', 'families', 'sources', 'mic_histogram', 'top_peptides',
       'selectivity', 'mic_summary', 'length_histogram'])

d = probe('records (all)', '/api/records?page=1&page_size=5',
          ['records', 'total', 'total_pages'], ['total', 'total_pages'])
if d:
    r0 = d['records'][0]
    print(f'      欄位數: {len(r0)}  樣本: rid={r0["rid"]} name={r0["name"]!r} '
          f'value={r0["value_display"]!r} org={r0["org_group"]}')

probe('records filter org+family',
      '/api/records?org=EC&family=MIC&page_size=3', ['total'])
probe('records filter indicator', '/api/records?indicator=MBC&page_size=3', ['total'])
probe('records filter source', '/api/records?source=DBASSP&page_size=3', ['total'])
probe('records filter value range',
      '/api/records?min_value=1&max_value=10&page_size=3', ['total'])
probe('records free text q', '/api/records?q=CATH-1&page_size=3', ['total'])
probe('records sort value desc',
      '/api/records?sort=value&order=desc&page_size=3', ['total'])
probe('records page 5', '/api/records?page=5&page_size=20', ['page'])
probe('peptides', '/api/peptides?page_size=5', ['peptides', 'total'])
probe('peptides filter org', '/api/peptides?org=SA&page_size=5', ['total'])

probe('search sequence exact', '/api/search?q=AKKFAKKFAKKFAKKFAKKFAKKF&limit=3',
      ['hits', 'query_type', 'match_type'],
      ['query_type', 'match_type', 'total_peptides'])
probe('search data_id', '/api/search?q=DBAASPS_1293&limit=3', ['hits', 'match_type'])
probe('search series', '/api/search?q=EC-000015&limit=3', ['hits', 'match_type'])
probe('search name', '/api/search?q=CATH-1&limit=5', ['hits', 'match_type'])
probe('search similar', '/api/search?q=AKKFAKKFAKKFAKKFAKKFAAKFAKKF&limit=3',
      ['hits', 'match_type', 'notes'])
probe('search min_identity 30',
      '/api/search?q=AKKFAKKFAKKFAKKFAKKFAAKFAKKF&limit=3&min_identity=30', ['hits'])
probe('search mode=name', '/api/search?q=CATH-1&mode=name&limit=5', ['hits'])
probe('search not found', '/api/search?q=ZZZZNOTAPEPTIDE&limit=3',
      ['not_found', 'notes'])
probe('suggest', '/api/suggest?q=CATH&limit=8', [])

probe('peptide detail', '/api/peptide/14978',
      ['pid', 'sequence', 'summary', 'records', 'names'])
probe('record detail', '/api/record/50739', ['rid', 'labels', 'value_display'])

print()
print('--- CSV 匯出 ---')
t0 = time.time()
try:
    with urllib.request.urlopen(
            BASE + '/api/records/export?org=EC&family=MIC&page_size=5', timeout=180) as r:
        data = r.read()
        print(f'export (EC+MIC): {len(data)} bytes in {(time.time()-t0)*1000:.0f}ms')
        head = data.decode('utf-8-sig').splitlines()
        print('  表頭:', head[0])
        print('  筆數:', len(head) - 1)
        print('  範例:', head[1][:220] if len(head) > 1 else '(空)')
except Exception as e:
    print('export FAIL', e)

t0 = time.time()
try:
    with urllib.request.urlopen(
            BASE + '/api/records/export?columns=rid,name,value,unit,organism',
            timeout=300) as r:
        data = r.read()
        print(f'export (全部): {len(data):,} bytes in {(time.time()-t0)*1000:.0f}ms, '
              f'{data.decode("utf-8-sig").count(chr(10))-1:,} 筆')
except Exception as e:
    print('export ALL FAIL', e)

print()
print('--- 跨菌種彙整（矩陣）CSV ---')
t0 = time.time()
try:
    with urllib.request.urlopen(
            BASE + '/api/export/matrix?pid=14559', timeout=180) as r:
        data = r.read()
        head = data.decode('utf-8-sig').splitlines()
        print(f'export matrix (單一): {len(data)} bytes in {(time.time()-t0)*1000:.0f}ms')
        print('  表頭:', head[0][:200])
        print('  列數:', len(head) - 1)
except Exception as e:
    print('export matrix FAIL', e)

t0 = time.time()
try:
    with urllib.request.urlopen(
            BASE + '/api/export/matrix?pid=5,10591', timeout=180) as r:
        data = r.read()
        head = data.decode('utf-8-sig').splitlines()
        print(f'export matrix (批次): {len(data)} bytes in {(time.time()-t0)*1000:.0f}ms, '
              f'{len(head)-1} 列')
except Exception as e:
    print('export matrix (批次) FAIL', e)

print()
print('--- 胜肽清單（依效力）CSV ---')
for org in ('ALL', 'MTB'):
    t0 = time.time()
    try:
        with urllib.request.urlopen(
                BASE + f'/api/export/peptides?org={org}', timeout=300) as r:
            data = r.read()
            head = data.decode('utf-8-sig').splitlines()
            print(f'export peptides ({org}): {len(data):,} bytes in '
                  f'{(time.time()-t0)*1000:.0f}ms, {len(head)-1:,} 列')
            print('  表頭:', head[0][:200])
            print('  首列:', head[1][:160] if len(head) > 1 else '(空)')
    except Exception as e:
        print(f'export peptides ({org}) FAIL', e)

print()
print('--- 靜態檔 ---')
try:
    with urllib.request.urlopen(BASE + '/', timeout=30) as r:
        b = r.read()
        print(f'GET /  -> HTTP {r.status}, {len(b)} bytes')
except Exception as e:
    print('GET / FAIL', e)
