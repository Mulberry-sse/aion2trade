# -*- coding: utf-8 -*-
import re
import paramiko

c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect("8.134.99.145", username="root", password="Sangsien1112.", timeout=30)

def run(cmd):
    _, o, e = c.exec_command(cmd)
    return o.read().decode(errors="replace").strip(), e.read().decode(errors="replace").strip()

out, _ = run("curl -s --max-time 10 http://127.0.0.1:8787/ | grep -o '__DT = \"[^\"]*\"' | head -1")
m = re.search(r'"([^"]+)"', out)
tok = m.group(1) if m else ""
print("token:", tok[:12])
if tok:
    out, _ = run("curl -s -o /dev/null -w '%%{http_code}' --max-time 10 'http://127.0.0.1:8787/api/data/craft?t=%s'" % tok)
    print("/api/data/craft (tw/kr):", out)
    out, _ = run("curl -s -w ' [%%{http_code}]' --max-time 10 'http://127.0.0.1:8787/api/data/craft?srv=gl&t=%s' | head -c 120" % tok)
    print("/api/data/craft?srv=gl:", out)
    out, _ = run("curl -s -o /dev/null -w '%%{http_code}' --max-time 10 'http://127.0.0.1:8787/api/data/inherit?t=%s'" % tok)
    print("/api/data/inherit:", out)
out, _ = run("curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:8787/widget")
print("/widget:", out)
c.close()