# -*- coding: utf-8 -*-
"""Deploy 打造計算機 配方伺服器切換 (臺/韓 <-> 國際服):
th_dashboard_full.py + th_dashboard.html + th_widget.html -> /opt/th/, 備份+重啟+驗證。
用法: python _deploy_craftsrv.py  (在 aion2trade/server/ 下執行)"""
import os
import re
import time

import paramiko

SERVER, USER, PASSWORD = "8.134.99.145", "root", "Sangsien1112."
HERE = os.path.dirname(os.path.abspath(__file__))

UPLOADS = [
    (os.path.join(HERE, "th_dashboard_full.py"), "/opt/th/th_dashboard.py"),
    (os.path.join(HERE, "th_dashboard.html"), "/opt/th/th_dashboard.html"),
    (os.path.join(HERE, "th_widget.html"), "/opt/th/th_widget.html"),
]

for p, _ in UPLOADS:
    if not os.path.exists(p):
        raise SystemExit("[!] 缺少本地文件: %s" % p)

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(SERVER, username=USER, password=PASSWORD, timeout=30)


def run(cmd):
    _, o, e = c.exec_command(cmd)
    out = o.read().decode(errors="replace").strip()
    err = e.read().decode(errors="replace").strip()
    return out, err


ts = int(time.time())
print("== 備份 ==")
for _, dst in UPLOADS:
    out, err = run("cp -f %s %s.bak.%d 2>/dev/null && echo ok || echo skip" % (dst, dst, ts))
    print("  %s: %s" % (dst, out or err))

print("== 上傳 ==")
s = c.open_sftp()
for src, dst in UPLOADS:
    sz = os.path.getsize(src)
    s.put(src, dst)
    print("  %s (%d bytes) -> %s" % (os.path.basename(src), sz, dst))
s.close()

print("== 語法檢查 ==")
out, err = run("python3 -c \"import ast;ast.parse(open('/opt/th/th_dashboard.py',encoding='utf-8').read());print('syntax ok')\"")
print("  " + (out or err))

print("== 重啟 th-dashboard ==")
out, err = run("systemctl restart th-dashboard && sleep 2 && systemctl is-active th-dashboard")
print(out or err)
for i in range(30):
    out, err = run("curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8787/api/meta")
    if out == "200":
        print("  dashboard up after ~%ds" % (i * 5 + 2))
        break
    time.sleep(5)
else:
    print("  [!] dashboard 未在 150s 內就緒")

print("== 驗證 ==")
# 取首頁簽發的 data token
out, err = run("curl -s --max-time 10 http://127.0.0.1:8787/ | grep -o '__DT = \"[^\"]*\"' | head -1")
tok = ""
m = re.search(r'"([^"]+)"', out)
if m:
    tok = m.group(1)
print("  token: %s" % (tok[:12] + "…" if tok else "(none)"))
if tok:
    out, err = run("curl -s -o /dev/null -w '%%{http_code}' --max-time 10 'http://127.0.0.1:8787/api/data/craft?t=%s'" % tok)
    print("  /api/data/craft (臺/韓): %s" % out)
    out, err = run("curl -s -w ' [%%{http_code}]' --max-time 10 'http://127.0.0.1:8787/api/data/craft?srv=gl&t=%s' | head -c 120" % tok)
    print("  /api/data/craft?srv=gl: %s" % out)
    out, err = run("curl -s -o /dev/null -w '%%{http_code}' --max-time 10 'http://127.0.0.1:8787/api/data/inherit?t=%s'" % tok)
    print("  /api/data/inherit: %s" % out)
out, err = run("curl -s -o /dev/null -w '%%{http_code}' --max-time 10 http://127.0.0.1:8787/widget")
print("  /widget: %s" % out)

c.close()
print("DONE")