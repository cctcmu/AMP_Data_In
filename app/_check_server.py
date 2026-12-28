# _check_server.py — 快速檢查 8766 有沒有活著（含所有 endpoints）
import sys, urllib.request, json, socket, time

BASE = "http://127.0.0.1:8766"

# TCP 前置探測
try:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(3)
    s.connect(('127.0.0.1', 8766))
    s.close()
    print("TCP 8766: reachable")
except Exception as e:
    print(f"TCP 8766: FAIL {e}")
    sys.exit(1)

# 測所有 endpoints
ENDPOINTS = [
    "/api/health",
    "/api/statistics",
    "/api/provenance?limit=5",
    "/api/heatmap?limit=5",
    "/api/search?q=HBV&limit=3",
    "/api/record?rid=1",
    "/api/peptide?q=A&limit=3",
    "/api/orgs",
    "/api/targets",
    "/api/assays",
    "/api/files",
]

ok = 0
fail = 0
for ep in ENDPOINTS:
    t0 = time.time()
    try:
        r = urllib.request.urlopen(BASE + ep, timeout=10)
        data = json.loads(r.read())
        ok += 1
        # 簡略顯示回應結構
        if isinstance(data, dict) and 'items' in data:
            detail = f"{len(data['items'])} items"
        elif isinstance(data, dict) and 'results' in data:
            detail = f"{len(data['results'])} results"
        elif isinstance(data, dict) and 'cells' in data:
            detail = f"{len(data['cells'])} cells"
        else:
            detail = str(len(data)) + " keys"
        print(f"  {ep.split('?')[0]}: 200 {time.time()-t0:.2f}s {detail}")
    except Exception as e:
        fail += 1
        print(f"  {ep.split('?')[0]}: FAIL {time.time()-t0:.2f}s {str(e)[:60]}")

print(f"result: {ok} ok / {fail} fail (of {len(ENDPOINTS)})")
if fail == 0:
    print("✅ all endpoints healthy")
else:
    print("⚠️ degraded")
