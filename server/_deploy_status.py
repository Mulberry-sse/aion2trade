# -*- coding: utf-8 -*-
"""部署「三服交易行/挂单状态分离」:
   th_dashboard_full.py → /opt/th/th_dashboard.py + th_dashboard.html + th_admin.html (必傳)
   gl_config.json / th_live_gl.py (比對 md5, 不同才傳)
   備份 + 語法檢查 + 重啟 th-dashboard (如有變也重啟 th-live-gl) + 驗證 /api/visits 與 /api/admin/overview。
   用法: python -X utf8 _deploy_status.py  (在 aion2trade/server/ 下執行)"""
import hashlib
import json
import os
import time

import paramiko

SERVER, USER = "8.134.99.145", "root"
PASSWORDS = ["Sangsien1112.", "Sangsien1112"]  # 先試帶點, 失敗再試不帶點
HERE = os.path.dirname(os.path.abspath(__file__))

MANDATORY = [
    (os.path.join(HERE, "th_dashboard_full.py"), "/opt/th/th_dashboard.py"),
    (os.path.join(HERE, "th_dashboard.html"), "/opt/th/th_dashboard.html"),
    (os.path.join(HERE, "th_admin.html"), "/opt/th/th_admin.html"),
]
OPTIONAL = [
    (os.path.join(HERE, "gl_config.json"), "/opt/th/gl_config.json"),
    (os.path.join(HERE, "th_live_gl.py"), "/opt/th/th_live_gl.py"),
]
for p, _ in MANDATORY + OPTIONAL:
    if not os.path.exists(p):
        raise SystemExit("[!] 缺少本地文件: %s" % p)


def md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
used_pw = None
for pw in PASSWORDS:
    try:
        c.connect(SERVER, username=USER, password=pw, timeout=30)
        used_pw = pw
        break
    except paramiko.AuthenticationException:
        continue
else:
    raise SystemExit("[!] SSH 認證失敗 (試過 %r)" % PASSWORDS)
print("SSH 連線成功 (password=%r)" % used_pw)


def run(cmd):
    _, o, e = c.exec_command(cmd)
    return o.read().decode(errors="replace").strip(), e.read().decode(errors="replace").strip()


# 0) 現況
print("== 現況 ==")
out, err = run("systemctl is-active th-dashboard th-live th-live-kr th-live-gl 2>&1 | tr '\\n' ' '")
print("  services:", out or err)

# 1) 遠端 md5 比對
remote = {}
for _, dst in MANDATORY + OPTIONAL:
    out, _ = run("md5sum %s 2>/dev/null | cut -d' ' -f1" % dst)
    remote[dst] = out or "(missing)"

print("== 比對 (本地 vs 伺服器) ==")
to_upload = []
for src, dst in MANDATORY:
    same = md5(src) == remote.get(dst)
    print("  %-22s %s" % (os.path.basename(dst), "相同(仍上傳)" if same else "不同 → 上傳"))
    to_upload.append((src, dst))
gl_restart = False
for src, dst in OPTIONAL:
    same = md5(src) == remote.get(dst)
    print("  %-22s %s" % (os.path.basename(dst), "相同" if same else "不同 → 上傳"))
    if not same:
        to_upload.append((src, dst))
        if dst.endswith(("th_live_gl.py", "gl_config.json")):
            gl_restart = True

# 2) 備份
ts = int(time.time())
print("== 備份 ==")
for _, dst in to_upload:
    out, err = run("cp -f %s %s.bak.%d 2>/dev/null && echo ok || echo skip" % (dst, dst, ts))
    print("  %s.bak.%d : %s" % (dst, ts, out or err))

# 3) 上傳
print("== 上傳 ==")
s = c.open_sftp()
for src, dst in to_upload:
    s.put(src, dst)
    print("  %s (%d bytes) -> %s" % (os.path.basename(src), os.path.getsize(src), dst))
s.close()

# 4) 語法檢查
print("== 語法檢查 ==")
out, err = run("python3 -c \"import ast;ast.parse(open('/opt/th/th_dashboard.py',encoding='utf-8').read());print('syntax ok')\"")
print("  /opt/th/th_dashboard.py:", out or err)
if gl_restart:
    out, err = run("python3 -c \"import ast;ast.parse(open('/opt/th/th_live_gl.py',encoding='utf-8').read());print('syntax ok')\"")
    print("  /opt/th/th_live_gl.py:", out or err)

# 5) 重啟
print("== 重啟 ==")
out, err = run("systemctl restart th-dashboard && sleep 2 && systemctl is-active th-dashboard")
print("  th-dashboard:", out or err)
if gl_restart:
    out, err = run("systemctl restart th-live-gl && sleep 2 && systemctl is-active th-live-gl")
    print("  th-live-gl:", out or err)
for i in range(36):
    out, _ = run("curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:8787/api/meta")
    if out == "200":
        print("  dashboard 就绪 (~%ds)" % (i * 5 + 2))
        break
    time.sleep(5)
else:
    print("  [!] dashboard 未在 180s 內就緒, 請查 journalctl -u th-dashboard")

# 等首次探测完成 (挂单状态由探测线程写入)
print("  等待首次探测...")
time.sleep(18)

# 6) 驗證 /api/visits (公開, 前台指示燈數據源)
print("== 驗證 /api/visits ==")
out, err = run("curl -s --max-time 10 http://127.0.0.1:8787/api/visits")
try:
    v = json.loads(out)
    keys = ["feed", "feed_err", "feed_kr", "feed_kr_err", "feed_gl", "feed_gl_err",
            "sales", "sales_info", "sales_kr", "sales_kr_info", "sales_gl", "sales_gl_info"]
    for k in keys:
        print("  %-16s = %r" % (k, v.get(k, "<缺!>")))
except Exception as ex:
    print("  [!] 解析失敗 %s: %s" % (ex, out[:400]))

# 7) 驗證 /api/admin/overview (取一個 admin token)
print("== 驗證 /api/admin/overview ==")
out, err = run(
    "python3 -c \"import json;d=json.load(open('/opt/th/th_out/users.json',encoding='utf-8-sig'));"
    "us=d.get('users',{});tk=d.get('tokens',{});"
    "admins=[u for u,r in us.items() if isinstance(r,dict) and r.get('admin')];"
    "print(next((t for t,u in tk.items() if u in admins),''))\"")
tok = out.strip()
if not tok:
    print("  [!] 找不到 admin token, 跳過 (後台頁面本身可正常打開)")
else:
    out, err = run("curl -s --max-time 10 'http://127.0.0.1:8787/api/admin/overview?token=%s'" % tok)
    try:
        o = json.loads(out)
        for k in ["feed_hb", "feed_kr", "feed_kr_hb", "feed_kr_ok", "feed_kr_fail", "feed_kr_err",
                  "feed_gl", "feed_gl_hb", "sales", "sales_t", "sales_kr", "sales_t_kr",
                  "sales_gl", "sales_t_gl", "fb_via", "kr_via", "gl_via",
                  "th-dashboard", "th-live", "th-live-kr", "th-live-gl"]:
            print("  %-16s = %r" % (k, o.get(k, "<缺!>")))
    except Exception as ex:
        print("  [!] 解析失敗 %s: %s" % (ex, out[:400]))

# 8) 狀態文件 + 服務
print("== 狀態文件 ==")
for f in ("live_status.json", "live_status_kr.json", "live_status_gl.json"):
    out, err = run("cat /opt/th/th_out/%s 2>/dev/null | head -c 240" % f)
    print("  %s: %s" % (f, out or err or "(空)"))
out, err = run("systemctl is-active th-dashboard th-live th-live-kr th-live-gl 2>&1 | tr '\\n' ' '")
print("== 最終 services ==", out or err)

c.close()
print("DONE")