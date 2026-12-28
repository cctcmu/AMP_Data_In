# -*- coding: utf-8 -*-
"""產生 SHA256SUMS.txt，並可選擇直接上傳到 GitHub Releases。

用法：
  python deploy/release.py --repo owner/repo --tag v1.20            # 只算校驗檔，並印出上傳步驟
  set GITHUB_TOKEN=ghp_xxx  (Windows)
  python deploy/release.py --repo owner/repo --tag v1.20 --build    # 先編譯再發佈
  python deploy/release.py --repo owner/repo --tag v1.20 --notes "- 修正 XXX"

沒有 GITHUB_TOKEN 時只會寫出 SHA256SUMS.txt 並顯示手動上傳步驟（GitHub 網站 Releases → Draft a new release）。
有 token 時：建立/更新該 tag 的 release，上傳 AMP_Data_In.exe 與 SHA256SUMS.txt 兩個附件。
注意：release 必須是正式發佈（不是 draft / prerelease），/releases/latest 才會回傳它。
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE_DEFAULT = os.path.join(ROOT, 'AMP_Data_In.exe')
SUMS = os.path.join(ROOT, 'SHA256SUMS.txt')
API = 'https://api.github.com'


def normalize_repo(s):
    s = s.strip('/')
    if s.startswith('https://github.com/'):
        s = s[len('https://github.com/'):]
    return s


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def api(method, url, token, data=None, content_type='application/json'):
    headers = {
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/vnd.github+json',
        'User-Agent': 'AMP-Data-In-Release',
        'X-GitHub-Api-Version': '2022-11-28',
    }
    if data is not None:
        headers['Content-Type'] = content_type
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            body = r.read()
            return r.status, (json.loads(body.decode('utf-8')) if body else {})
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', 'replace')
        raise SystemExit('GitHub API 錯誤 %s %s: %s' % (e.code, url, body[:800]))


def upload_asset(upload_url, path, token):
    name = os.path.basename(path)
    url = upload_url.split('{')[0] + '?name=' + urllib.parse.quote(name)
    with open(path, 'rb') as f:
        data = f.read()
    return api('PUT', url, token, data=data, content_type='application/octet-stream')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--repo', default=os.environ.get('GITHUB_REPO', ''), help='GitHub owner/repo')
    ap.add_argument('--tag', default='', help='版本標籤，例如 v1.20（預設 v + deploy/version.txt）')
    ap.add_argument('--notes', default='', help='release 說明')
    ap.add_argument('--exe', default=EXE_DEFAULT)
    ap.add_argument('--build', action='store_true', help='先執行 deploy/build_portable.py')
    args = ap.parse_args()

    if args.build:
        subprocess.run([sys.executable, os.path.join(ROOT, 'deploy', 'build_portable.py')], check=True)

    if not os.path.exists(args.exe):
        raise SystemExit('找不到 EXE：' + args.exe + '（可加 --build 先編譯）')

    with open(os.path.join(ROOT, 'deploy', 'version.txt'), 'r', encoding='utf-8') as f:
        version = f.read().strip()
    tag = args.tag.strip() or ('v' + version)
    if tag.lstrip('vV') != version:
        print('提醒：tag %s 與 deploy/version.txt (%s) 不一致，啟動器會拒絕已發佈的 EXE。' % (tag, version))

    digest = sha256_file(args.exe)
    with open(SUMS, 'w', encoding='utf-8', newline='\n') as f:
        f.write('%s  %s\n' % (digest, os.path.basename(args.exe)))
    print('SHA256SUMS.txt:', SUMS)
    print(digest, os.path.basename(args.exe))

    token = os.environ.get('GITHUB_TOKEN', '').strip()
    repo = args.repo.strip()
    if not repo:
        raise SystemExit('請用 --repo owner/repo 指定 GitHub 倉庫')
    if not token:
        print('')
        print('尚未設定 GITHUB_TOKEN，請手動上傳：')
        print('  1. 開 https://github.com/%s/releases → Draft a new release' % repo)
        print('  2. Tag：%s（create new tag）' % tag)
        print('  3. 附件加入：%s 與 %s' % (args.exe, SUMS))
        print('  4. Publish release（不要存成 draft）')
        return

    slug = normalize_repo(repo)

    # 找既有 release；沒有就建立
    try:
        _, rel = api('GET', '%s/repos/%s/releases/tags/%s' % (API, slug, tag), token)
    except SystemExit:
        status, rel = api('POST', '%s/repos/%s/releases' % (API, slug), token, data=json.dumps({
            'tag_name': tag,
            'target_commitish': 'main',
            'name': 'AMP BioActivity ' + tag,
            'body': args.notes or ('AMP BioActivity v' + version),
            'draft': False,
            'prerelease': False,
        }).encode('utf-8'))

    # 移除同名舊附件後重新上傳
    for asset in rel.get('assets', []):
        if asset.get('name') in ('AMP_Data_In.exe', 'SHA256SUMS.txt'):
            api('DELETE', '%s/repos/%s/releases/assets/%s' % (API, slug, asset['id']), token)

    _, a1 = upload_asset(rel['upload_url'], args.exe, token)
    print('上傳:', a1.get('name'), a1.get('size'), 'bytes')
    _, a2 = upload_asset(rel['upload_url'], SUMS, token)
    print('上傳:', a2.get('name'), a2.get('size'), 'bytes')
    print('完成:', rel.get('html_url'))


if __name__ == '__main__':
    main()
