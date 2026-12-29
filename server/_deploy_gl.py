# -*- coding: utf-8 -*-
"""Deploy 國際服交易行框架: th_dashboard_full.py + th_live_gl.py + th_dashboard.html + th_admin.html + th-live-gl.service
→ /opt/th/ + /etc/systemd/system/, 備份 + enable --now th-live-gl + 重啟 th-dashboard + 驗證。
用法: python _deploy_gl.py  (在 aion2trade/server/ 下執行)"""
import os
import time

import paramiko

SERVER, USER, PASSWORD = "8.134.99.145", "root", "Sangsien1112."
HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.abspath(os.path.join(HERE, "..", ".."))

UPLOADS = [
    (os.path.join(HERE, "th_dashboard_full.py"), "/opt/th/th_dashboard.py"),
    (os.path.join(HERE, "th_live_gl.py"), "/opt/th/th_live_gl.py"),
    (os.path.join(HERE, "th_dashboard.html"), "/opt/th/th_dashboard.html"),
    (os.path.join(HERE, "th_admin.html"), "/opt/th/th_admin.html"),
    (os.path.join(WS, "_glwork", "th-live-gl.service"), "/etc/systemd/system/th-live-gl.service"),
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
# 0) 現況快照
print("== 現況 ==")
out, err = run("ls /opt/th/ | head -40; echo ---; systemctl is-active th-dashboard th-live th-live-kr th-live-gl 2>&1 | tr '\\n' ' '")
print(out)

# 1) 備份
print("== 備份 ==")
for _, dst in UPLOADS:
    out, err = run("cp -f %s %s.bak.%d 2>/dev/null && echo ok || echo skip" % (dst, dst, ts))
    print("  %s.bak.%d : %s" % (dst, ts, out or err))

# 2) 上傳
print("== 上傳 ==")
s = c.open_sftp()
for src, dst in UPLOADS:
    sz = os.path.getsize(src)
    s.put(src, dst)
    print("  %s (%d bytes) -> %s" % (os.path.basename(src), sz, dst))
s.close()

# 3) 語法檢查
print("== 語法檢查 ==")
for f in ("/opt/th/th_dashboard.py", "/opt/th/th_live_gl.py"):
    out, err = run("python3 -c \"import ast;ast.parse(open('%s',encoding='utf-8').read());print('syntax ok')\"" % f)
    print("  %s: %s" % (f, out or err))

# 4) systemd: 安裝並啟動 th-live-gl
print("== th-live-gl ==")
out, err = run("systemctl daemon-reload && systemctl enable --now th-live-gl 2>&1 | tail -2; sleep 3; systemctl is-active th-live-gl")
print(out or err)

# 5) 重啟 th-dashboard (索引加載需 60-80s)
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
    print("  [!] dashboard 未在 150s 內就緒, 請手動檢查 journalctl -u th-dashboard")

# 6) 驗證
print("== 驗證 ==")
out, err = run("curl -s --max-time 10 http://127.0.0.1:8787/api/gl/meta | head -c 400")
print("  /api/gl/meta: " + out)
out, err = run("curl -s --max-time 10 http://127.0.0.1:8787/api/gl/indices | head -c 200")
print("  /api/gl/indices: " + out)
out, err = run("curl -s --max-time 10 'http://127.0.0.1:8787/api/gl/series?key=x&server=70&hours=24' | head -c 120")
print("  /api/gl/series: " + out)
out, err = run("curl -s --max-time 10 http://127.0.0.1:8787/api/kr/meta | head -c 120")
print("  /api/kr/meta (回归属性): " + out)
out, err = run("sleep 8; cat /opt/th/th_out/live_status_gl.json 2>/dev/null | head -c 300")
print("  live_status_gl.json: " + (out or err))
out, err = run("tail -5 /opt/th/th_live_gl.log 2>/dev/null")
print("  th_live_gl.log:\n    " + (out or err).replace("\n", "\n    "))
out, err = run("systemctl is-active th-dashboard th-live th-live-kr th-live-gl 2>&1 | tr '\\n' ' '")
print("  services: " + out)

c.close()
print("DONE")