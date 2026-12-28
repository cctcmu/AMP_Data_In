import time, urllib.request, json, threading

BASE = "http://127.0.0.1:8766"

# 測 heatmap 在不同並發下回應時間
results = []
results_lock = threading.Lock()

def test_heatmap(concurrency, label):
    t0 = time.time()
    errors = []
    lock = threading.Lock()
    def _h():
        try:
            r = urllib.request.urlopen(BASE + "/api/heatmap?limit=3", timeout=30)
            data = json.loads(r.read())
            with lock:
                results.append((label, time.time() - t0, len(data)))
        except Exception as e:
            with lock:
                errors.append(str(e)[:60])
    threads = [threading.Thread(target=_h) for _ in range(concurrency)]
    for t in threads: t.start()
    for t in threads: t.join()
    print(f"{label}: {time.time()-t0:.2f}s, {len(errors)} errors")

# 先單獨測
test_heatmap(1, "single")
time.sleep(2)
# 3 並發
test_heatmap(3, "3 concurrent")
time.sleep(2)
# 5 並發
test_heatmap(5, "5 concurrent")
time.sleep(2)
# 10 並發
test_heatmap(10, "10 concurrent")
