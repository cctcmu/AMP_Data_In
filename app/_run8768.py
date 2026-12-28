import sys, os, threading, traceback
sys.path.insert(0, os.getcwd())
os.chdir(r"C:\Users\chieh\Downloads\LANDrop\AMP_DATA_IN (2)\app")

# Monkey-patch ThreadingHTTPServer 把每支 thread 的異常寫到檔案
import http.server as hs
_orig_handle = hs.ThreadingHTTPServer

class SafeServer(_orig_handle):
    def process_request(self, request, client_address):
        try:
            super().process_request(request, client_address)
        except Exception:
            with open('crash.log', 'a') as f:
                f.write('=== process_request ===\n')
                traceback.print_exc(file=f)

# 啟動 server
import server as srv
import argparse
args = argparse.Namespace(host='0.0.0.0', port=8768, db=r'data\amp.db')
srv.SVC = srv.DataService(args.db)
st = srv.SVC.search.stats()
print(f'[OK] {st["total_records"]:,} records ready on port 8768')

# 用原始 ThreadingHTTPServer（不 patch）
from http.server import ThreadingHTTPServer
httpd = ThreadingHTTPServer((args.host, args.port), srv.Handler)
httpd.daemon_threads = True

def _warmup():
    try: srv.SVC.analytics()
    except Exception as e: print(f'[warmup] {e}', file=sys.stderr)
threading.Thread(target=_warmup, daemon=True).start()

# 用 signal 在 12 秒後自己結束
import signal
def _exit(sig, frame):
    print('\n[auto-exit] signal received')
    httpd.server_close()
    sys.exit(0)
signal.signal(signal.SIGTERM, _exit)

print('--> http://127.0.0.1:8768/')
try:
    httpd.serve_forever()
except Exception:
    with open('crash.log', 'a') as f:
        f.write('=== serve_forever ===\n')
        traceback.print_exc(file=f)
    raise
