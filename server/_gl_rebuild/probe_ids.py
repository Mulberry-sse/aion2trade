# -*- coding: utf-8 -*-
import json
import io
import os
import re
import sys
from collections import defaultdict

import openpyxl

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

n2i = defaultdict(set)
import html
for i, n in db.items():
    n2i[norm(html.unescape(n))].add(str(i))

def dump(en):
    cands = sorted(n2i.get(norm(en), []))
    print("====", en, cands)
    for i in cands:
        v = bak["craft_r"].get(i)
        print("  ", i, "| meta:", mi.get(i, ["MISSING"])[1:5], "| twqr:", twq.get(i),
              "| cache:", (cache.get(i) or {}).get("name"), "kr=" , (cache.get(i) or {}).get("kr"),
              "| bak_i:", v["i"] if v else None, "q=", v.get("q") if v else None)

for en in ["Artisan's Splendent Orichalcum Longsword", "Orichalcum Longsword", "True Dragon Lord Longsword", "Splendent True Dragon Lord Longsword", "Noble Dragon Lord Longsword"]:
    dump(en)

# find a 2-candidate example among table targets
wb = openpyxl.load_workbook(G + r"\recipes.xlsx", read_only=True, data_only=True)
ws = wb["材料明细"]
tens = sorted({r[8] for r in ws.iter_rows(values_only=True) if r and r[0]})
two = [t for t in tens if len(n2i.get(norm(t), [])) == 2]
print("== 2-cand examples:", two[:5])
for t in two[:4]:
    dump(t)