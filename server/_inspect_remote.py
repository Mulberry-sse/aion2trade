# -*- coding: utf-8 -*-
"""Temp: inspect remote /opt/th layout + th-dashboard service + /update serving."""
import paramiko

SERVER, USER, PASSWORD = "8.134.99.145", "root", "Sangsien1112."
c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(SERVER, username=USER, password=PASSWORD, timeout=30)

CMDS = [
    ("public /api/chars/ocr", "curl -s --max-time 10 https://aion2trade.asia/api/chars/ocr | head -c 300; echo"),
    ("nginx api proxy config", "grep -nE 'location|proxy_pass' /etc/nginx/sites-enabled/* 2>/dev/null | grep -iE 'api|proxy_pass|calc' | head -30"),
    ("nginx full calc/api locations", "awk '/location/{print NR\": \"$0} /proxy_pass/{print NR\":   \"$0}' /etc/nginx/sites-enabled/* 2>/dev/null | head -50"),
]
for title, cmd in CMDS:
    _, o, e = c.exec_command(cmd)
    out = o.read().decode(errors="replace").strip()
    err = e.read().decode(errors="replace").strip()
    print("=" * 20, title, "=" * 20)
    if out:
        print(out)
    if err:
        print("[stderr]", err[:200])
c.close()