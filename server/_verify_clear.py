# -*- coding: utf-8 -*-
"""Verify the clearAll endpoint on the live server, then restore the user's
   records by re-POST (no restart). Runs the heavy lifting server-side via
   urllib to avoid shell-escaping JSON."""
import paramiko

SERVER, USER, PASSWORD = "8.134.99.145", "root", "Sangsien1112."

SERVER_SCRIPT = r'''# -*- coding: utf-8 -*-
import json, urllib.request
BASE = "http://127.0.0.1:8787"
def get(p):
    with urllib.request.urlopen(BASE + p, timeout=15) as r:
        return json.loads(r.read().decode())
def post(p, obj):
    req = urllib.request.Request(BASE + p, data=json.dumps(obj).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode())

before = get("/api/chars/ocr")
recs = before.get("records") or []
print("BEFORE: %d records, names=%s" % (len(recs), [r.get("name") for r in recs]))

res = post("/api/chars/ocr", {"clearAll": True})
print("clearAll ->", json.dumps(res, ensure_ascii=False))

after = get("/api/chars/ocr")
print("AFTER clear: %d records" % len(after.get("records") or []))

for r in recs:
    post("/api/chars/ocr", {"name": r.get("name"), "serverId": r.get("serverId"),
                            "window": r.get("window"), "ts": r.get("ts"),
                            "pairs": r.get("pairs"), "reset": True})
print("re-POSTed %d records" % len(recs))

restored = get("/api/chars/ocr")
rr = restored.get("records") or []
print("AFTER restore: %d records, names=%s" % (len(rr), [r.get("name") for r in rr]))
for r in rr:
    print("  %s: %d pairs" % (r.get("name"), len(r.get("pairs") or [])))
'''

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect(SERVER, username=USER, password=PASSWORD, timeout=30)
s = c.open_sftp()
with s.file("/tmp/verify_clear.py", "w") as f:
    f.write(SERVER_SCRIPT)
s.close()
_, o, e = c.exec_command("python3 /tmp/verify_clear.py")
print(o.read().decode(errors="replace"))
err = e.read().decode(errors="replace").strip()
if err:
    print("[stderr]", err)
c.close()