# -*- coding: utf-8 -*-
"""Deploy v1.4.12: th_dashboard_full.py + calc.html + aion2trade.exe + version.json → /opt/th/, 備份 + 重啟 th-dashboard + 驗證。
用法: python _deploy_v1412.py  (在 aion2trade/server/ 下執行; 需先完成 cargo build --release)"""
import os
import time

import paramiko

SERVER, USER, PASSWORD = "8.134.99.145", "root", "Sangsien1112."
HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.abspath(os.path.join(HERE, "..", ".."))

SRC_DASH = os.path.join(HERE, "th_dashboard_full.py")
SRC_CALC = os.path.join(HERE, "calc.html")
SRC_VER = os.path.join(HERE, "version.json")
SRC_EXE = os.path.join(WS, "th-desktop", "src-tauri", "target", "release", "aion2trade.exe")

ts = int(time.time())
# (本地路徑, 遠端路徑)
UPLOADS = [
    (SRC_DASH, "/opt/th/th_dashboard.py"),
    (SRC_CALC, "/opt/th/calc.html"),
    (SRC_EXE, "/opt/th/update/aion2trade.exe"),
    (SRC_VER, "/opt/th/update/version.json"),
    (SRC_VER, "/opt/th/version.json"),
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


# 1) 備份遠端現有文件
print("== 備份 ==")
for _, dst in UPLOADS:
    out, err = run("cp -f %s %s.bak.%d 2>/dev/null && echo ok || echo skip" % (dst, dst, ts))
    print("  %s -> %s.bak.%d : %s" % (dst, dst, ts, out or err))

# 2) 上傳
print("== 上傳 ==")
s = c.open_sftp()
for src, dst in UPLOADS:
    sz = os.path.getsize(src)
    s.put(src, dst)
    print("  %s (%d bytes) -> %s" % (os.path.basename(src), sz, dst))
s.close()

# 3) 遠端語法檢查 th_dashboard.py
print("== 語法檢查 ==")
out, err = run("python3 -c \"import ast;ast.parse(open('/opt/th/th_dashboard.py',encoding='utf-8').read());print('syntax ok')\"")
print("  " + (out or err))

# 4) 重啟 th-dashboard
print("== 重啟 th-dashboard ==")
out, err = run("systemctl restart th-dashboard && sleep 2 && systemctl is-active th-dashboard")
print("  " + (out or err))

# 5) 驗證
print("== 驗證 ==")
out, err = run("curl -s http://127.0.0.1:8787/update/version.json 2>/dev/null || cat /opt/th/update/version.json")
print("  /update/version.json: " + out)
out, err = run("ls -la /opt/th/update/aion2trade.exe /opt/th/th_dashboard.py /opt/th/calc.html")
print("  " + out)
out, err = run("curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8787/calc")
print("  GET /calc http: " + out)

c.close()
print("DONE")