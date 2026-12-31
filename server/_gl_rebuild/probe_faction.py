# -*- coding: utf-8 -*-
import json
import io
import os
import sys
from collections import defaultdict

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
R = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server"

db = json.load(io.open(R + r"\_gl_rebuild\db_names.json", encoding="utf-8"))
print("== db_names Orichalcum Longsword:")
for i, n in db.items():
    if "Orichalcum Longsword" in n and "Expert" not in n and "Artisan" not in n and "Splendent" not in n:
        print("  ", i, n)

tw = json.load(io.open(R + r"\data_craft.json", encoding="utf-8"))
qr = tw.get("craft_qr", {})
cn = tw.get("craft_n", {})
print("== TW craft_qr count:", len(qr), list(qr.items())[:12])
by = defaultdict(list)
for i, n in cn.items():
    by[n].append(i)
dup = {n: v for n, v in by.items() if len(v) > 1}
print("== TW same-name multi-id:", len(dup))
for n, v in list(dup.items())[:10]:
    print("  ", n, [(i, qr.get(i)) for i in v])

meta = json.load(io.open(os.path.expandvars(r"%TEMP%\glmeta.json"), encoding="utf-8"))
print("== glmeta Orichalcum Longsword:")
for it in meta.get("items", []):
    if it[1] and ("奥里哈康长剑" in it[1] or "奧里哈康長劍" in it[1]):
        print("  ", it)

bak = json.load(io.open(R + r"\data_craft_gl.json.bak", encoding="utf-8"))
bqr = bak.get("craft_qr", {})
print("== bak craft_qr count:", len(bqr), list(bqr.items())[:12])