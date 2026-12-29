# -*- coding: utf-8 -*-
"""Deploy v1.4.12 NSIS installer → /opt/th/update/: 上傳版本化 setup.exe + 覆蓋下載連結用的 Aion2trade-setup.exe。
用法: python _deploy_installer.py  (在 aion2trade/server/ 下執行; 需先完成 tauri build)"""
import os

import paramiko

SERVER, USER, PASSWORD = "8.134.99.145", "root", "Sangsien1112."
HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.abspath(os.path.join(HERE, "..", ".."))
SRC = os.path.join(WS, "th-desktop", "src-tauri", "target", "release", "bundle", "nsis", "Aion2trade_1.4.12_x64-setup.exe")

DST_VER = "/opt/th/update/Aion2trade_1.4.12_x64-setup.exe"
DST_LINK = "/opt/th/update/Aion2trade-setup.exe"

if not os.path.exists(SRC):
    raise SystemExit("[!] 缺少本地安装包: %s" % SRC)

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(SERVER, username=USER, password=PASSWORD, timeout=30)


def run(cmd):
    _, o, e = c.exec_command(cmd)
    return o.read().decode(errors="replace").strip(), e.read().decode(errors="replace").strip()


print("== 現況 /opt/th/update/ ==")
out, err = run("ls -la /opt/th/update/ | grep -iE 'setup|version' || true")
print(out or err)

print("== 上傳版本化安装包 ==")
s = c.open_sftp()
s.put(SRC, DST_VER)
print("  %s (%d bytes) -> %s" % (os.path.basename(SRC), os.path.getsize(SRC), DST_VER))
s.close()

print("== 覆蓋下載連結副本 ==")
out, err = run("cp -f %s %s && echo ok || echo fail" % (DST_VER, DST_LINK))
print("  %s -> %s : %s" % (DST_VER, DST_LINK, out or err))

print("== 驗證 ==")
out, err = run("ls -la /opt/th/update/Aion2trade_1.4.12_x64-setup.exe /opt/th/update/Aion2trade-setup.exe")
print(out or err)

c.close()
print("DONE")