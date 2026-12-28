# 直接執行 server.py 的內容，port 8768
import sys, os, threading, time, traceback
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.chdir(os.path.dirname(os.path.abspath(__file__)))

import server as srv
from http.server import ThreadingHTTPServer

db = srv.DataService(os.path.join('data', 'amp.db'))
srv.SVC = db
st = db.search.stats()
print(f'[OK] {st["total_records"]:,} records, starting on port 8768')

httpd = ThreadingHTTPServer(('0.0.0.0', 8768), srv.Handler)
httpd.daemon_threads = True
print(f'--> http://127.0.0.1:8768/')

def _warm():
    try:
        db.analytics()
        print('[OK] warmup done')
    except Exception:
        traceback.print_exc()

threading.Thread(target=_warm, daemon=True).start()

try:
    httpd.serve_forever()
except KeyboardInterrupt:
    print('\n[stopped]')
finally:
    httpd.server_close()
