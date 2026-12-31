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

import html
n2i = defaultdict(set)
for i, n in db.items():
    n2i[norm(html.unescape(n))].add(str(i))
for i, n in bak.get("craft_n", {}).items():
    n2i[norm(n)].add(str(i))
for rid, rec in cache.items():
    if rec.get("name"):
        n2i[norm(html.unescape(rec["name"]))].add(str(rid))

twq = tw.get("craft_qr", {})
mi = {str(it[0]): it for it in meta.get("items", [])}
def lvl(i):
    it = mi.get(i)
    a = (it and it[5]) or []
    if 60 in a: return 60
    if 70 in a: return 70
    return 0

wb = openpyxl.load_workbook(G + r"\recipes.xlsx", read_only=True, data_only=True)
ws = wb["材料明细"]
rows = [r for r in ws.iter_rows(values_only=True)][1:]
groups = defaultdict(list)
part_of = {}
for r in rows:
    if not r or not r[0]: continue
    fac, mode, tcn, bcn, mtype, mname, qty, men, ten = r[:9]
    groups[(fac, mode, ten, None if bcn == "—" else bcn)].append((mtype, mname, men, qty))
# part column from faction sheets
for sn, enc in [("天族制造", 3), ("魔族制造", 3), ("天族继承打造", 4), ("魔族继承打造", 4)]:
    for r in list(wb[sn].iter_rows(values_only=True))[1:]:
        if r and r[0] and r[enc]:
            part_of[r[enc]] = r[1]

print("== A. shared EN names: faction recipe diff?")
byen = defaultdict(dict)
for (fac, mode, ten, base), mats in groups.items():
    if mode == "制造":
        byen[ten][fac] = tuple(sorted((norm(m[2]), m[3]) for m in mats))
diff = 0
for n, d in byen.items():
    if len(d) == 2 and d["天族"] != d["魔族"]:
        diff += 1
        print("  DIFF", n, d["天族"], "||", d["魔族"])
print("  total shared:", sum(1 for d in byen.values() if len(d) == 2), "diff:", diff)

print("== B. target EN candidate multiplicity")
cnt = defaultdict(int)
samples = []
ten_names = sorted({g[2] for g in groups})
for n in ten_names:
    c = sorted(n2i.get(norm(n), []))
    cnt[len(c)] += 1
    if len(c) > 2 and len(samples) < 12:
        samples.append((n, [(i, twq.get(i), lvl(i)) for i in c]))
print("  multiplicity:", dict(cnt))
for s in samples: print("  ", s)

print("== C. material EN multiplicity")
mcnt = defaultdict(int)
msamp = []
mats_names = sorted({m[2] for g in groups.values() for m in g if norm(m[2]) not in ()})
for n in mats_names:
    c = sorted(n2i.get(norm(n), []))
    mcnt[len(c)] += 1
    if len(c) > 1 and len(msamp) < 15:
        msamp.append((n, [(i, twq.get(i), lvl(i)) for i in c]))
print("  multiplicity:", dict(mcnt))
for s in msamp: print("  ", s)
zero = [n for n in mats_names if not n2i.get(norm(n))]
print("  materials with 0 candidates:", len(zero), zero[:20])
zt = [n for n in ten_names if not n2i.get(norm(n))]
print("  targets with 0 candidates:", len(zt), zt[:20])