# -*- coding: utf-8 -*-
import json
import io
import os
import re
import sys
from collections import defaultdict

import openpyxl
import html

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
R = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server"
G = R + r"\_gl_rebuild"

def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())

db = json.load(io.open(G + r"\db_names.json", encoding="utf-8"))
bak = json.load(io.open(R + r"\data_craft_gl.json.bak", encoding="utf-8"))
cache = json.load(io.open(G + r"\a2h_cache.json", encoding="utf-8"))
tw = json.load(io.open(R + r"\data_craft.json", encoding="utf-8"))
meta = json.load(io.open(os.path.expandvars(r"%TEMP%\glmeta.json"), encoding="utf-8"))
twq = tw.get("craft_qr", {})
mi = {str(it[0]): it for it in meta.get("items", [])}
bak_r = set(bak.get("craft_r", {}).keys())
bak_n = bak.get("craft_n", {})

# name -> ids from db_names only (the full 10583 grid)
dbn = defaultdict(set)
for i, n in db.items():
    dbn[norm(html.unescape(n))].add(str(i))

targets = ["Celestial Dragon Lord Bow", "Dark Dragon Lord Bow", "True Dragon Lord Longsword",
           "Splendent True Dragon Lord Longsword", "Noble Dragon Lord Longsword",
           "Horned Dragon Lord Longsword", "Artisan's Diamond Earrings", "Orichalcum Longsword"]
for t in targets:
    print("====", t)
    for i in sorted(dbn.get(norm(t), [])):
        inbak = i in bak_r
        print("   ", i, "| META" if i in mi else "| ----", "| kr=", (cache.get(i) or {}).get("kr"),
              "| qr=", twq.get(i), "| IN_BAK" if inbak else "| notbak",
              "| bakname=", bak_n.get(i, ""))