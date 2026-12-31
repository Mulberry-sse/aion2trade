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

cache = json.load(io.open(G + r"\a2h_cache.json", encoding="utf-8"))
tw = json.load(io.open(R + r"\data_craft.json", encoding="utf-8"))
meta = json.load(io.open(os.path.expandvars(r"%TEMP%\glmeta.json"), encoding="utf-8"))
twq = tw.get("craft_qr", {})
mi = {str(it[0]): it for it in meta.get("items", [])}

wb = openpyxl.load_workbook(G + r"\recipes.xlsx", read_only=True, data_only=True)
ws = wb["材料明细"]
rows = [r for r in ws.iter_rows(values_only=True)][1:]
groups = defaultdict(list)
for r in rows:
    if not r or not r[0]: continue
    fac, mode, tcn, bcn, mtype, mname, qty, men, ten = r[:9]
    key = (fac, mode, ten, "" if bcn in (None, "—") else bcn)
    groups[key].append((mtype, mname, men, qty))

# count groups per (faction, target)
byft = defaultdict(list)
for (fac, mode, ten, base), mats in groups.items():
    byft[(fac, ten)].append((mode, base, len(mats)))

print("== targets with >1 group in same faction (multi-recipe/multi-base):")
multi = {k: v for k, v in byft.items() if len(v) > 1}
print("count:", len(multi))
for k, v in sorted(multi.items())[:25]:
    print("  ", k, v)

print("\n== Dragon Lord line: table groups vs cache recipes")
for target in ["Celestial Dragon Lord Bow", "Dark Dragon Lord Bow", "True Dragon Lord Longsword",
               "Noble Dragon Lord Longsword", "Splendent True Dragon Lord Longsword"]:
    print("----", target)
    # table groups
    for (fac, mode, ten, base), mats in sorted(groups.items()):
        if ten == target:
            msum = [(m[1], m[3]) for m in mats]
            print("   TABLE", fac, mode, "base=", base, "mats=", msum)
    # candidate ids + cache recipes
    cands = [i for i in cache if cache[i].get("name") and norm(html.unescape(cache[i]["name"])) == norm(target)]
    for i in sorted(cands):
        comps = [(c[1], c[2]) for c in cache[i].get("comps", [])]
        print("   CACHE", i, "qr=", twq.get(i), "kr=", cache[i].get("kr"), "comps=", comps)