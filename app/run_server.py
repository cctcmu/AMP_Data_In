# run_server.py — AMP 伺服器自動重啟監督器（Python 版）
# 用法：python app/run_server.py
# 雙重保護：
#   1. Windows Job Object — 整個 process tree 被 kill 時 supervisor 也能存活
#   2. 無限 retry loop — server 崩潰後 3s 自動重啟
import os, subprocess, sys, time, ctypes, struct

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 8766
RETRY_DELAY = 3

# ── Windows Job Object（讓 supervisor 本身不受外部 kill）──────────
_kernel32 = None
_job_handle = None

def _create_job():
    global _kernel32, _job_handle
    try:
        _kernel32 = ctypes.windll.kernel32
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 2
        limits = (ctypes.c_long * 12)()
        limits[0] = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        h = _kernel32.CreateJobObjectW(None, None)
        if h:
            _kernel32.SetInformationJobObject(
                h, 9, ctypes.byref(limits), ctypes.sizeof(limits)
            )
            _job_handle = h
    except Exception:
        pass

def _join_job(proc):
    if _kernel32 and _job_handle:
        try:
            _kernel32.AssignProcessToJobObject(_job_handle, proc._handle)
        except Exception:
            pass

def main():
    _create_job()
    log = os.path.join(HERE, 'server_supervisor.log')
    with open(log, 'a', encoding='utf-8') as f:
        f.write(f"=== supervisor pid={os.getpid()} job=on ===\n")
    while True:
        ts = time.strftime('%H:%M:%S')
        with open(log, 'a', encoding='utf-8') as f:
            f.write(f"[{ts}] starting server on port {PORT}\n")
        proc = subprocess.Popen(
            [sys.executable, '-B', '-u', os.path.join(HERE, 'server.py'),
             '--host', '0.0.0.0', '--port', str(PORT)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=HERE,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,  # 獨立 process group
        )
        _join_job(proc)
        with open(log, 'a', encoding='utf-8') as f:
            f.write(f"[{ts}] server pid={proc.pid}\n")
        proc.wait()
        code = proc.returncode
        ts2 = time.strftime('%H:%M:%S')
        with open(log, 'a', encoding='utf-8') as f:
            f.write(f"[{ts2}] server exited code={code}, retry in {RETRY_DELAY}s\n")
        time.sleep(RETRY_DELAY)

if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print("\nsupervisor stopped")
