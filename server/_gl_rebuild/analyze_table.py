# -*- coding: utf-8 -*-
import json
import io
import sys
from collections import defaultdict, Counter

import openpyxl

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
XL = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server\_gl_rebuild\recipes.xlsx"
wb = openpyxl.load_workbook(XL, read_only=True, data_only=True)
ws = wb["材料明细"]
rows = list(ws.iter_rows(values_only=True))
hdr = rows[0]
print("header:", hdr)
data = [r for r in rows[1:] if r and r[0]]
print("rows:", len(data))

# group by (faction, mode, target_en, base_en)
groups = defaultdict(list)
for r in data:
    fac, mode, tgt_cn, base_cn, mtype, mname, qty, men, ten = r[:9]
    groups[(fac, mode, ten, base_cn if base_cn != "—" else None)].append((mtype, mname, men, qty))

print("groups:", len(groups))
print("mode values:", Counter(g[1] for g in groups))
print("faction values:", Counter(g[0] for g in groups))
print("mtype values:", Counter(m[0] for g in groups for m in g[1]))

# targets with multiple bases (rule 5)
tb = defaultdict(set)
for (fac, mode, ten, base) in groups:
    tb[(fac, mode, ten)].add(base)
multi = {k: v for k, v in tb.items() if len(v) > 1}
print("targets with >1 base:", len(multi))
for k, v in list(multi.items())[:10]:
    print("  ", k, v)

# same EN target name across factions?
byen = defaultdict(set)
for (fac, mode, ten, base) in groups:
    byen[ten].add((fac, mode))
both = {k: v for k, v in byen.items() if len({f for f, m in v}) > 1}
print("EN names appearing in BOTH factions:", len(both))
for k in list(both)[:10]:
    print("  ", k, sorted(both[k]))

# craft-mode groups: sample one full
for g, mats in list(groups.items())[:3]:
    print("GRP", g, mats)
# inherit group sample
ig = [g for g in groups if g[1] == "继承"][0]
print("INHERIT GRP", ig)
for m in groups[ig]:
    print("   ", m)

# TW data: same craft_n different ids + qr
tw = json.load(io.open(r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server\data_craft.json", encoding="utf-8"))
cn = tw.get("craft_n", {})
qr = tw.get("craft_qr", {})
by = defaultdict(list)
for i, n in cn.items():
    by[n].append(i)
dup = {n: v for n, v in by.items() if len(v) > 1}
print("TW same-name multi-id:", len(dup))
for n, v in list(dup.items())[:8]:
    print("  ", n, [(i, qr.get(i)) for i in v])
print("TW qr sample:", list(qr.items())[:10])