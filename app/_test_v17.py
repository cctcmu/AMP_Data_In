import sys, os, json, traceback
sys.path.insert(0, r"C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\app")
os.chdir(r"C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\app")
try:
    from server import DataService
    db = DataService(r"data\amp.db")
    # 測試 statistics
    print("=== statistics(MIC, org_group) ===")
    d = db.statistics({'metric': 'MIC', 'group_by': 'org_group'})
    print(json.dumps({k: v for k,v in d.items() if k != 'distribution'}, ensure_ascii=False, default=str))
    for g, s in sorted(d.get('distribution', {}).items(), key=lambda x: -(x[1].get('n',0) if x[1] else 0)):
        print(f"  {g}: n={s.get('n')} med={s.get('median')} mean={s.get('mean')}")
    # 測試雙群
    print("\n=== statistics(MIC, EC vs PA) ===")
    d2 = db.statistics({'metric': 'MIC', 'org_a': 'EC', 'org_b': 'PA'})
    c = d2.get('comparison')
    if c and 'error' in c:
        print("  ERR:", c['error'])
    else:
        print(f"  EC n={c['n_a']} med={c['median_a']}  vs  PA n={c['n_b']} med={c['median_b']}")
        print(f"  t={c['t_stat']} df={c['df']} p={c['p_ttest']}  d={c['cohens_d']}  sig={c['significant_005']}")
    # 測試 provenance
    print("\n=== provenance(rid=1) ===")
    d3 = db.provenance({'rid': 1})
    if 'error' in d3:
        print("  ERR:", d3['error'])
    else:
        print(f"  rid={d3['rid']} source={d3.get('source_folder')} medium={d3.get('medium')}")
        print(f"  ref={d3.get('reference','')[:60]}")
        if d3.get('peptide'):
            print(f"  peptide: {d3['peptide']['sequence']} (len {d3['peptide']['length']})")
    # 測試 heatmap
    print("\n=== heatmap(limit=3) ===")
    d4 = db.heatmap({'limit': 3})
    print(f"  peptides={len(d4.get('peptides',[]))} organisms={d4.get('organisms')}")
    for p in d4.get('peptides', []):
        print(f"  {p.get('name','?')}: cells={list(p.get('cells',{}).keys())}")
except Exception:
    traceback.print_exc()
