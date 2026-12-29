# -*- coding: utf-8 -*-
"""Deploy OCR 清除数据 feature:
   th_dashboard_full.py -> /opt/th/th_dashboard.py  (restart required)
   calc.html            -> /opt/th/calc.html         (static, no restart)
   Then verify the clearAll endpoint, backing up + restoring ocrstats.json
   so the user's existing records survive the test."""
import os, time, json
import paramiko

SERVER, USER, PASSWORD = "8.134.99.145", "root", "Sangsien1112."
HERE = os.path.dirname(os.path.abspath(__file__))
SRC_DASH = os.path.join(HERE, "th_dashboard_full.py")
SRC_CALC = os.path.join(HERE, "calc.html")
UPLOADS = [(SRC_DASH, "/opt/th/th_dashboard.py"), (SRC_CALC, "/opt/th/calc.html")]
OCR_JSON = "/opt/th/th_out/ocrstats.json"   # WS=/opt/th, DST=WS/th_out
ts = int(time.time())

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(SERVER, username=USER, password=PASSWORD, timeout=30)

def run(cmd):
    _, o, e = c.exec_command(cmd)
    return o.read().decode(errors="replace").strip(), e.read().decode(errors="replace").strip()

def ocr_count():
    out, _ = run("curl -s http://127.0.0.1:8787/api/chars/ocr")
    try:
        return len(json.loads(out).get("records") or [])
    except Exception:
        return -1

# 1) backups
print("== backup ==")
for _, dst in UPLOADS:
    out, err = run("cp -f %s %s.bak.%d && echo ok" % (dst, dst, ts))
    print("  %s -> %s" % (dst, out or err))
out, err = run("cp -f %s %s.pretest.%d && echo ok" % (OCR_JSON, OCR_JSON, ts))
print("  %s -> %s" % (OCR_JSON, out or err))

# 2) upload
print("== upload ==")
s = c.open_sftp()
for src, dst in UPLOADS:
    s.put(src, dst)
    print("  %s (%d bytes) -> %s" % (os.path.basename(src), os.path.getsize(src), dst))
s.close()

# 3) syntax check
print("== syntax ==")
out, err = run("python3 -c \"import ast;ast.parse(open('/opt/th/th_dashboard.py',encoding='utf-8').read());print('syntax ok')\"")
print("  " + (out or err))

# 4) restart
print("== restart th-dashboard ==")
out, err = run("systemctl restart th-dashboard && sleep 2 && systemctl is-active th-dashboard")
print("  " + (out or err))

# 5) verify page + records before
print("== verify ==")
out, _ = run("curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8787/calc")
print("  GET /calc http: " + out)
n_before = ocr_count()
print("  records BEFORE clear: %d" % n_before)

# 6) functional test of clearAll
print("== test clearAll ==")
out, _ = run("curl -s -X POST http://127.0.0.1:8787/api/chars/ocr -H 'Content-Type: application/json' -d '{\"clearAll\": true}'")
print("  POST clearAll -> " + out)
n_after = ocr_count()
print("  records AFTER clear: %d%s" % (n_after, "  (app may be re-collecting)" if n_after > 0 else ""))

# 7) restore user's ocrstats.json + restart so existing records survive
print("== restore ocrstats.json + restart ==")
out, err = run("cp -f %s.pretest.%d %s && echo restored" % (OCR_JSON, ts, OCR_JSON))
print("  " + (out or err))
out, err = run("systemctl restart th-dashboard && sleep 2 && systemctl is-active th-dashboard")
print("  " + (out or err))
n_restored = ocr_count()
print("  records AFTER restore: %d" % n_restored)

c.close()
print("DONE")