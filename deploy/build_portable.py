# -*- coding: utf-8 -*-
"""重建成一件式 EXE：AMP_Data_In.exe

需求：Windows、安裝好的 Python 3.12（與目前系統同版）、ml_venv、.NET Framework csc.exe。
流程：
  1. 複製系統執行所需檔案到 .build_portable/payload
  2. 複製可攜 Python（stdlib）並把 ml_venv 的 ML 套件併入 site-packages
  3. 壓縮成 payload.zip
  4. 用 csc.exe 把 payload.zip 內嵌進 AMP_Data_In.exe（deploy/launcher.cs + deploy/version.cs）

用法：python deploy/build_portable.py [--version 1.20] [--out AMP_Data_In.exe] [--reuse-payload]
  版本號預設讀 deploy/version.txt；發佈新版本前先改這個檔案。
  --reuse-payload 會沿用上次的 payload.zip（只重編 EXE，適合只改啟動器 / 版本號）。
"""
import argparse
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, 'app')
DEPLOY = os.path.join(ROOT, 'deploy')
BUILD = os.path.join(ROOT, '.build_portable')
PAYLOAD = os.path.join(BUILD, 'payload')
RUNTIME = os.path.join(PAYLOAD, 'python')
ZIP_PATH = os.path.join(BUILD, 'payload.zip')
OUT_EXE = os.path.join(ROOT, 'AMP_Data_In.exe')
CSC = r'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'


def copytree(src, dst, ignore=None):
    os.makedirs(dst, exist_ok=True)
    for name in os.listdir(src):
        if ignore and ignore(name, os.path.join(src, name)):
            continue
        s = os.path.join(src, name)
        d = os.path.join(dst, name)
        if os.path.isdir(s):
            shutil.copytree(s, d, dirs_exist_ok=True)
        else:
            shutil.copy2(s, d)


def read_version():
    with open(os.path.join(DEPLOY, 'version.txt'), 'r', encoding='utf-8') as f:
        v = f.read().strip()
    if not v:
        raise SystemExit('deploy/version.txt 是空的')
    return v


def write_version_cs(version):
    """把版本號寫成 AssemblyVersion / AssemblyFileVersion，啟動器執行時讀取。"""
    parts = version.split('.')
    if len(parts) == 2:
        parts += ['0', '0']
    elif len(parts) == 3:
        parts += ['0']
    elif len(parts) != 4:
        raise SystemExit('版本號格式應為 X.Y：' + version)
    full = '.'.join(parts)
    path = os.path.join(DEPLOY, 'version.cs')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('// 由 deploy/build_portable.py 依 deploy/version.txt 產生（不要手改）\n')
        f.write('using System.Reflection;\n')
        f.write('[assembly: AssemblyTitle("AMP_Data_In")]\n')
        f.write('[assembly: AssemblyVersion("' + full + '")]\n')
        f.write('[assembly: AssemblyFileVersion("' + full + '")]\n')
    return path


def build_payload(version=''):
    if os.path.exists(PAYLOAD):
        shutil.rmtree(PAYLOAD)
    os.makedirs(PAYLOAD)

    # 1) app 執行檔 + static + 資料庫（只帶正式 DB，不帶 .bak）
    app_dst = os.path.join(PAYLOAD, 'app')
    os.makedirs(os.path.join(app_dst, 'static'))
    os.makedirs(os.path.join(app_dst, 'data', 'models'))
    os.makedirs(os.path.join(app_dst, 'ml'))
    for f in ('server.py', 'amp_search.py', 'amp_fts.py', 'peptide_props.py',
              'activity.py'):
        shutil.copy2(os.path.join(APP, f), os.path.join(app_dst, f))
    for f in os.listdir(os.path.join(APP, 'static')):
        shutil.copy2(os.path.join(APP, 'static', f), os.path.join(app_dst, 'static', f))
    for f in ('amp.db', 'fts.db', 'supplement.db'):
        shutil.copy2(os.path.join(APP, 'data', f), os.path.join(app_dst, 'data', f))
    for f in os.listdir(os.path.join(APP, 'data', 'models')):
        shutil.copy2(os.path.join(APP, 'data', 'models', f), os.path.join(app_dst, 'data', 'models', f))
    for f in ('ml_server.py', 'model_features.py', 'features.py', 'ml_results.json',
              'mic_service.py'):
        src = os.path.join(APP, 'ml', f)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(app_dst, 'ml', f))
    # 版本號唯一來源：打包時寫入 app/version.txt（server.py 開機讀取，前端徽章自動更新）
    if version:
        with open(os.path.join(app_dst, 'version.txt'), 'w', encoding='utf-8', newline='') as f:
            f.write(version)

    # 2) 可攜 Python + ML 套件
    base_py = sys.base_prefix
    skip_top = {'tcl', 'include', 'libs', 'Scripts'}
    for name in os.listdir(base_py):
        if name in skip_top:
            continue
        s = os.path.join(base_py, name)
        d = os.path.join(RUNTIME, name)
        if os.path.isdir(s):
            shutil.copytree(s, d, dirs_exist_ok=True)
        else:
            shutil.copy2(s, d)
    site = os.path.join(RUNTIME, 'Lib', 'site-packages')
    ml_site = os.path.join(APP, 'ml_venv', 'Lib', 'site-packages')
    for name in os.listdir(ml_site):
        if name in ('pip', 'pip-25.0.1.dist-info') or name.endswith('.whl'):
            continue
        s = os.path.join(ml_site, name)
        d = os.path.join(site, name)
        if os.path.isdir(s):
            # torch 的 dist-info/licenses 有 269 字元超長路徑（Windows MAX_PATH 會爆），授權檔非執行必需，略過
            if name.endswith('.dist-info') and os.path.isdir(os.path.join(s, 'licenses')):
                os.makedirs(d, exist_ok=True)
                for sub in os.listdir(s):
                    if sub == 'licenses':
                        continue
                    ss, dd = os.path.join(s, sub), os.path.join(d, sub)
                    if os.path.isdir(ss):
                        shutil.copytree(ss, dd, dirs_exist_ok=True)
                    else:
                        shutil.copy2(ss, dd)
            else:
                shutil.copytree(s, d, dirs_exist_ok=True)
        else:
            shutil.copy2(s, d)

    # 3) 壓縮
    with zipfile.ZipFile(ZIP_PATH, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for dp, _dn, fn in os.walk(PAYLOAD):
            for f in fn:
                full = os.path.join(dp, f)
                arc = os.path.relpath(full, PAYLOAD).replace('\\', '/')
                z.write(full, arc)
    print('payload.zip:', round(os.path.getsize(ZIP_PATH) / 1048576, 1), 'MB')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--version', default='', help='版本號（預設讀 deploy/version.txt）')
    ap.add_argument('--out', default=OUT_EXE, help='輸出 EXE 路徑')
    ap.add_argument('--reuse-payload', action='store_true', help='沿用 .build_portable/payload.zip，不重建')
    args = ap.parse_args()

    version = args.version.strip() or read_version()
    os.makedirs(BUILD, exist_ok=True)

    if not args.reuse_payload or not os.path.exists(ZIP_PATH):
        build_payload(version)

    # 4) 編譯
    version_cs = write_version_cs(version)
    cmd = [
        CSC, '/nologo', '/target:winexe', '/codepage:65001',
        '/r:System.IO.Compression.dll', '/r:System.Windows.Forms.dll', '/r:System.Drawing.dll',
        '/r:System.Web.Extensions.dll',
        '/resource:' + ZIP_PATH + ',payload.zip',
        '/out:' + args.out,
        os.path.join(DEPLOY, 'launcher.cs'), version_cs,
    ]
    subprocess.run(cmd, check=True)
    print('EXE:', args.out, round(os.path.getsize(args.out) / 1048576, 1), 'MB', 'version', version)


if __name__ == '__main__':
    main()
