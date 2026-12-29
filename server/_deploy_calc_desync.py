# -*- coding: utf-8 -*-
"""Deploy calc.html OCR desync self-heal fix. FRONTEND ONLY -> no restart.
   /calc reads calc.html from disk per request, so uploading is enough.
   Verify the new self-heal marker (bhOcrStopping) is served by BOTH the
   python route (127.0.0.1:8787) and the public domain the app uses."""
import os, time
import paramiko

SERVER, USER, PASSWORD = "8.134.99.145", "root", "Sangsien1112."
HERE = os.path.dirname(os.path.abspath(__file__))
SRC_CALC = os.path.join(HERE, "calc.html")
DST = "/opt/th/calc.html"
ts = int(time.time())
local_size = os.path.getsize(SRC_CALC)

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(SERVER, username=USER, password=PASSWORD, timeout=30)

def run(cmd):
    _, o, e = c.exec_command(cmd)
    return o.read().decode(errors="replace").strip(), e.read().decode(errors="replace").strip()

# 1) backup
out, err = run("cp -f %s %s.bak.%d && echo ok" % (DST, DST, ts))
print("backup: %s" % (out or err))

# 2) upload
s = c.open_sftp()
s.put(SRC_CALC, DST)
s.close()
print("uploaded calc.html local=%d bytes -> %s" % (local_size, DST))

# 3) verify served bytes + marker on both routes
for label, url in [("python-8787", "http://127.0.0.1:8787/calc"),
                   ("public-aion2trade", "https://aion2trade.asia/calc")]:
    code, size = run("curl -s -o /dev/null -w '%%{http_code} %%{size_download}' %s" % url)
    hits = run("curl -s %s | grep -c bhOcrStopping" % url)[0]
    stop = run("curl -s %s | grep -c 'bhOcrStopping = true'" % url)[0]
    print("  %-20s http/size=%s  bhOcrStopping_hits=%s  set_true=%s" % (label, code, hits, stop))

c.close()
print("DONE local_size=%d" % local_size)