# -*- coding: utf-8 -*-
import sys, os, json, time
sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r'C:\Users\chieh\Desktop\AMP_DATA_IN\app')
from amp_search import AmpSearch

e = AmpSearch()
s = e.stats()
print('stats:', json.dumps(s, ensure_ascii=False, indent=1))
print()

tests = [
    ("序列 AKKFAKKFAKKFAKKFAKKFAKKF", "AKKFAKKFAKKFAKKFAKKFAKKF"),
    ("序列 Dermaseptin S4", "AAAKAALNAVLVGANA"),
    ("資料ID DBAASPS_1293", "DBAASPS_1293"),
    ("資料ID dbAMP_23432", "dbAMP_23432"),
    ("系列編號 EC-000015", "EC-000015"),
    ("owner_peptide_id 1293", "1293"),
    ("肽名稱 CATH-1", "CATH-1"),
    ("片段 KWLNALLHHGLNCAKGVLA", "KWLNALLHHGLNCAKGVLA"),
    ("近似 (少一殘基)", "AKKFAKKFAKKFAKKFAKKF"),
    ("近似 (置換)", "AKKFAKKFAKKFAKKFAAKFAKKF"),
    ("不存在", "ZZZZNOTAPEPTIDE"),
]

for label, q in tests:
    t0 = time.time()
    r = e.search(q, limit=3)
    dt = (time.time()-t0)*1000
    hits = r.get('hits', [])
    print(f'--- {label} | 型態={r["query_type"]} | 命中方式={r.get("match_type")} | {dt:.0f}ms | {len(hits)} 命中')
    for h in hits[:2]:
        m = h.get('match', {})
        print(f'    · {h.get("name") or "(無名稱)"} | len={h.get("length")} | 紀錄={h.get("n_records")} | match={m}')
        print(f'      序列: {h.get("sequence","")[:60]}')
        print(f'      名稱別名: {h.get("names", [])[:3]}')
        mx = h.get('summary', {}).get('matrix', {})
        print(f'      彙整列: {mx.get("rows")}  欄: {mx.get("cols")}')
        for label2 in (mx.get('rows') or [])[:3]:
            row = []
            for org in (mx.get('cols') or []):
                cell = mx['cells'].get(f'{label2}||{org}')
                row.append(f'{org}={cell["value_display"]}({cell["n"]})' if cell else f'{org}=-')
            print(f'        {label2:24} ' + '  '.join(row))
    if r.get('notes'):
        for nn in r['notes']: print('    註:', nn)
    print()
