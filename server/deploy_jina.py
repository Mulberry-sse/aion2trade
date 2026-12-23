# -*- coding: utf-8 -*-
"""部署 jina_scrape.py 到服务器 /opt/th/ (备份 + 上传 + 重写 1 分钟 timer + 重启 + 语法检查)。
用法: python3 deploy_jina.py  (在仓库 server/ 目录或任意位置执行均可, 源码取同目录 jina_scrape.py)"""
import os
import time

import paramiko

SERVER = "8.134.99.145"
USER = "root"
PASSWORD = "Sangsien1112."
SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jina_scrape.py")

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(SERVER, username=USER, password=PASSWORD, timeout=30)
ts = int(time.time())
_, o, e = c.exec_command(
    "cp /opt/th/jina_scrape.py /opt/th/jina_scrape.py.bak.%d "
    "&& cp /etc/systemd/system/th-jina.timer /etc/systemd/system/th-jina.timer.bak.%d "
    "&& echo backed_up" % (ts, ts))
print(o.read().decode().strip())
s = c.open_sftp()
s.put(SRC, "/opt/th/jina_scrape.py")
timer = """[Unit]
Description=Run jina scrape every 1 min

[Timer]
OnBootSec=1min
OnUnitActiveSec=1min
AccuracySec=10s

[Install]
WantedBy=timers.target
"""
with s.open("/etc/systemd/system/th-jina.timer", "w") as f:
    f.write(timer.replace("\r", ""))
s.close()
_, o, e = c.exec_command(
    "systemctl daemon-reload && systemctl restart th-jina.timer "
    "&& systemctl list-timers th-jina.timer --no-pager "
    "&& python3 -c \"import ast;ast.parse(open('/opt/th/jina_scrape.py').read());print('syntax ok')\"")
print(o.read().decode())
err = e.read().decode().strip()
if err:
    print("STDERR:", err[:300])
c.close()