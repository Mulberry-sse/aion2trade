# -*- coding: utf-8 -*-
"""快速上傳 th_dashboard.html / th_widget.html (HTML 熱載入, 不重啟)。"""
import os
import paramiko

SERVER, USER, PASSWORD = "8.134.99.145", "root", "Sangsien1112."
HERE = os.path.dirname(os.path.abspath(__file__))

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(SERVER, username=USER, password=PASSWORD, timeout=30)
s = c.open_sftp()
for name in ("th_dashboard.html", "th_widget.html"):
    src = os.path.join(HERE, name)
    sz = os.path.getsize(src)
    s.put(src, "/opt/th/" + name)
    print("%s (%d bytes) uploaded" % (name, sz))
s.close()
c.close()
print("DONE")