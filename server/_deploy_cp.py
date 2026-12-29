# -*- coding: utf-8 -*-
"""Deploy 戰力估算: th_widget.html → /opt/th/ (widget 路由每次請求重讀檔案, 免重啟服務)。
若 /opt/th/ui_icons/star.png 不存在一併上傳。用法: python _deploy_cp.py (在 aion2trade/server/ 下執行)"""
import os
import time

import paramiko

SERVER, USER, PASSWORD = "8.134.99.145", "root", "Sangsien1112."
HERE = os.path.dirname(os.path.abspath(__file__))

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
last = None
for i in range(5):
    try:
        c.connect(SERVER, username=USER, password=PASSWORD, timeout=30,
                  banner_timeout=60, auth_timeout=60)
        last = None
        break
    except Exception as ex:
        last = ex
        print("connect attempt %d failed: %s" % (i + 1, ex))
        time.sleep(10)
if last is not None:
    raise SystemExit("[!] SSH 連線失敗: %s" % last)


def run(cmd):
    _, o, e = c.exec_command(cmd)
    return o.read().decode(errors="replace").strip(), e.read().decode(errors="replace").strip()


ts = int(time.time())
# 0) 現況
out, err = run("ls -la /opt/th/th_widget.html; ls /opt/th/ui_icons/ | tr '\\n' ' '")
print("== 現況 ==\n" + out)

# 1) star.png 若無則上傳
s = c.open_sftp()
out, err = run("test -f /opt/th/ui_icons/star.png && echo yes || echo no")
if out != "yes":
    src = os.path.join(HERE, "ui_icons", "star.png")
    if not os.path.exists(src):
        raise SystemExit("[!] 缺少本地 ui_icons/star.png")
    s.put(src, "/opt/th/ui_icons/star.png")
    print("== 上傳 star.png ==")
else:
    print("== star.png 已存在, 跳過 ==")

# 2) 備份 + 上傳 th_widget.html
out, err = run("cp -f /opt/th/th_widget.html /opt/th/th_widget.html.bak.%d && echo ok" % ts)
print("== 備份 == %s" % (out or err))
src = os.path.join(HERE, "th_widget.html")
sz = os.path.getsize(src)
s.put(src, "/opt/th/th_widget.html")
print("== 上傳 == th_widget.html (%d bytes)" % sz)
s.close()

# 3) 驗證 (widget 路由即時讀檔, 免重啟)
print("== 驗證 ==")
out, err = run("ls -la /opt/th/th_widget.html")
print("  " + out)
out, err = run("curl -s --max-time 15 http://127.0.0.1:8787/widget | grep -c -e cptool -e CP-CORE-START")
print("  /widget 含 cptool/CP-CORE 標記行數: %s %s" % (out, err))
out, err = run("curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:8787/widget")
print("  /widget HTTP: %s" % out)

c.close()
print("DONE")