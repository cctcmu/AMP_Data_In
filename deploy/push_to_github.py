"""把本專案建立並上傳到 GitHub（不依賴 git 的 TLS，全部走 REST API）。

用法：
  set GITHUB_TOKEN=<有 repo 權限的 token>
  python deploy/push_to_github.py --repo AMP_Data_In [--private] [--release]

做什麼：
  1. 用 GET /user 取得帳號
  2. POST /user/repos 建立倉庫（已存在就跳過）
  3. 用 Git Data API（blobs → tree → commit → ref）把 `git ls-files` 的檔案推上 main
  4. --release：建立 v<version> Release 並上傳 AMP_Data_In.exe 與 SHA256SUMS.txt
"""
import argparse
import base64
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"


# 只上傳「運行必需」檔案（白名單）：
# 報告、截圖、測試腳本、開發工具、HC50 曲線挖掘大量輸出（只留前端註記 JSON）都不上傳。
RUNTIME_FILES = {
    'README.md', 'SHA256SUMS.txt',
    'app/server.py', 'app/run_server.py', 'app/amp_search.py', 'app/activity.py',
    'app/peptide_props.py', 'app/amp_fts.py', 'app/start.bat', 'app/start_ml.bat',
    'app/ml/ml_server.py', 'app/ml/mic_service.py', 'app/ml/features.py',
    'app/ml/model_features.py', 'app/ml/ml_results.json',
    'ACP_HC50_CURVE_MINING/output/08_final_dataset/hc50_web_nuances.json',
}
RUNTIME_PREFIXES = ('app/static/', 'deploy/')


def is_runtime_file(rel):
    rel = rel.replace(os.sep, '/')
    if rel in RUNTIME_FILES:
        return True
    if rel.startswith(RUNTIME_PREFIXES):
        return '__pycache__' not in rel and not rel.endswith('.pyc')
    return False


def req(method, url, token, data=None, raw=False, headers=None):
    body = None
    hdrs = {"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
            "User-Agent": "AMP_Data_In-publisher"}
    if headers:
        hdrs.update(headers)
    if data is not None:
        if raw:
            body = data
        else:
            body = json.dumps(data).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(r, timeout=120) as resp:
            text = resp.read()
            return resp.status, (json.loads(text) if text and not raw else text)
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")
        print(f"HTTP {e.code} {method} {url}\n{msg[:800]}", file=sys.stderr)
        raise


def tracked_files(root):
    out = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True)
    if out.returncode != 0:
        sys.exit("不在 git 倉庫內")
    names = [n for n in out.stdout.decode("utf-8").split("\0") if n]
    files = []
    for n in names:
        p = os.path.join(root, n)
        if not os.path.isfile(p):
            continue
        if not is_runtime_file(n):
            continue
        if os.path.getsize(p) > 90 * 1024 * 1024:
            print(f"跳過 >90MB 的檔案（請改放 Release 附件）: {n}")
            continue
        files.append((n, p))
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="AMP_Data_In")
    ap.add_argument("--private", action="store_true")
    ap.add_argument("--release", action="store_true")
    ap.add_argument("--root", default=".")
    args = ap.parse_args()
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        sys.exit("請先設定 GITHUB_TOKEN")
    root = os.path.abspath(args.root)

    _, user = req("GET", API + "/user", token)
    owner = user["login"]
    full = f"{owner}/{args.repo}"
    print("帳號:", owner, "→ 倉庫:", full)

    # 1. 建倉庫（已存在則略過）
    st, _ = (0, None)
    try:
        req("GET", f"{API}/repos/{full}", token)
        print("倉庫已存在，直接上傳")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        req("POST", API + "/user/repos", token, {
            "name": args.repo,
            "private": bool(args.private),
            "description": "AMP Data In – AMP 資料庫查詢與資料視覺化工作台（含一件式 EXE 與 GitHub 自動更新）",
            "has_issues": True, "has_wiki": False, "auto_init": False,
        })
        print("已建立倉庫")

    # 2. 上傳檔案（Git Data API）
    # 空倉庫（剛建立）還沒有 commit，Git Data API 會回 409 Git Repository is empty；
    # 先用 Contents API 建立一個初始 commit。
    try:
        req("GET", f"{API}/repos/{full}/branches/main", token)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        req("PUT", f"{API}/repos/{full}/contents/README.md", token, {
            "message": "chore: initialize repository",
            "content": base64.b64encode(b"# AMP Data In\n\nAMP \xe8\xb3\x87\xe6\x96\x99\xe5\xba\xab\xe6\x9f\xa5\xe8\xa9\xa2\xe8\x88\x87\xe8\xb3\x87\xe6\x96\x99\xe8\xa6\x96\xe8\xa6\xba\xe5\x8c\x96\xe5\xb7\xa5\xe4\xbd\x9c\xe5\x8f\xb0\n").decode("ascii"),
        })
        print("已建立初始 commit（空倉庫 bootstrap）")

    files = tracked_files(root)
    print(f"上傳 {len(files)} 個檔案…")
    entries, i = [], 0
    for rel, p in files:
        with open(p, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        _, blob = req("POST", f"{API}/repos/{full}/git/blobs", token, {"content": b64, "encoding": "base64"})
        entries.append({"path": rel.replace(os.sep, "/"), "mode": "100644", "type": "blob", "sha": blob["sha"]})
        i += 1
        if i % 20 == 0:
            print(f"  {i}/{len(files)}")
    _, tree = req("POST", f"{API}/repos/{full}/git/trees", token, {"tree": entries})
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
    msg = subprocess.run(["git", "log", "-1", "--pretty=%s"], cwd=root, capture_output=True, text=True).stdout.strip()
    _, commit = req("POST", f"{API}/repos/{full}/git/commits", token,
                    {"message": msg or "Initial commit", "tree": tree["sha"]})
    print("commit:", commit["sha"][:12], "(本機 HEAD", head[:12] + ")")

    # 3. 建立／更新 main 分支
    try:
        req("GET", f"{API}/repos/{full}/git/ref/heads/main", token)
        req("PATCH", f"{API}/repos/{full}/git/refs/heads/main", token,
            {"sha": commit["sha"], "force": True})
        print("main 已更新")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        req("POST", f"{API}/repos/{full}/git/refs", token,
            {"ref": "refs/heads/main", "sha": commit["sha"]})
        print("main 已建立")
    req("PATCH", f"{API}/repos/{full}", token, {"default_branch": "main"})

    if not args.release:
        print("完成:", f"https://github.com/{full}")
        return

    # 4. 建立 Release 並上傳附件
    ver = open(os.path.join(root, "deploy", "version.txt"), encoding="utf-8").read().strip()
    tag = "v" + ver
    exe = os.path.join(root, "AMP_Data_In.exe")
    asset = os.path.join(root, "SHA256SUMS.txt")
    if not os.path.exists(asset):
        import hashlib
        with open(asset, "w", encoding="utf-8") as f:
            h = hashlib.sha256(open(exe, "rb").read()).hexdigest()
            f.write(f"{h}  AMP_Data_In.exe\n")
    try:
        req("GET", f"{API}/repos/{full}/releases/tags/{tag}", token)
        print("Release", tag, "已存在，略過建立")
        _, rel = req("GET", f"{API}/repos/{full}/releases/tags/{tag}", token)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        _, rel = req("POST", f"{API}/repos/{full}/releases", token, {
            "tag_name": tag, "target_commitish": "main", "name": tag,
            "body": "",
        })
        print("已建立 Release", tag)
    for path, name, ctype in [(exe, "AMP_Data_In.exe", "application/octet-stream"),
                              (asset, "SHA256SUMS.txt", "text/plain")]:
        if not os.path.exists(path):
            print("略過（不存在）:", path)
            continue
        with open(path, "rb") as f:
            blob = f.read()
        url = f"{UPLOADS}/repos/{full}/releases/{rel['id']}/assets?name={urllib.parse.quote(name)}"
        req("POST", url, token, blob, raw=True, headers={"Content-Type": ctype})
        print("已上傳", name, f"({len(blob)/1048576:.1f} MB)")
    print("完成:", rel["html_url"])


if __name__ == "__main__":
    main()
