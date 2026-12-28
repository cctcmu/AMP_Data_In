import urllib.request, json, time, sys, threading, socket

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

ok = 0
fail = 0
fail_lock = threading.Lock()
fails = []
ENDPOINTS = [
    "/api/health",
    "/api/statistics",
    "/api/provenance?limit=5",
    "/api/heatmap?limit=5",
]

def _hit():
    global ok, fail
    for ep in ENDPOINTS:
        try:
            r = urllib.request.urlopen(BASE + ep, timeout=10)
            data = json.loads(r.read())
            with fail_lock:
                ok += 1
        except Exception as e:
            with fail_lock:
                fail += 1
                fails.append(f"{ep.split('?')[0]}: {str(e)[:60]}")

# 先測一次確認各 endpoint 可用
print("  single-shot check:")
for ep in ENDPOINTS:
    t0 = time.time()
    try:
        r = urllib.request.urlopen(BASE + ep, timeout=15)
        data = json.loads(r.read())
        keys = list(data.keys())[:3]
        print(f"  {ep.split('?')[0]}: 200 {time.time()-t0:.1f}s {keys}")
    except Exception as e:
        print(f"  {ep.split('?')[0]}: FAIL {time.time()-t0:.1f}s {str(e)[:60]}")

# 5 threads × 4 endpoints × 3 rounds = 60 hits
threads = []
for t in range(5):
    th = threading.Thread(target=lambda: [ _hit() for _ in range(3) ])
    threads.append(th)
    th.start()
for th in threads:
    th.join()

total = 5 * len(ENDPOINTS) * 3
print(f"concurrent: {ok} ok / {fail} fail (of {total})")
if fails:
    print("  sample errors:", fails[:5])
else:
    print("  all endpoints OK")
