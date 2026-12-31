# -*- coding: utf-8 -*-
import json, io, os, re, sys, html
from collections import defaultdict, Counter
import opencc
import openpyxl

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
R = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server"
G = R + r"\_gl_rebuild"
OUT = io.open(G + r"\cat_report.txt", "w", encoding="utf-8")
def P(*a): OUT.write(" ".join(str(x) for x in a) + "\n")

db = json.load(io.open(G + r"\db_names.json", encoding="utf-8"))
meta = json.load(io.open(os.path.expandvars(r"%TEMP%\glmeta.json"), encoding="utf-8"))
mi = {str(it[0]): it for it in meta.get("items", [])}
en = {str(i): html.unescape(n) for i, n in db.items()}

# META distinct (c1,c2)
c1c2 = Counter()
for iid, it in mi.items():
    c1c2[(it[2], it[3])] += 1
P("== META distinct (c1,c2):")
for (c1, c2), n in sorted(c1c2.items()):
    P("   ", repr(c1), repr(c2), n)

# EN last-word -> (c1,c2) from META
t2c = defaultdict(Counter)
for iid, it in mi.items():
    e = en.get(iid)
    if not e: continue
    last = e.strip().split()[-1] if e.strip() else ""
    t2c[last][(it[2], it[3])] += 1
P("\n== EN-lastword -> (c1,c2) [from META]:")
for t in sorted(t2c):
    P("   ", repr(t), dict(t2c[t]))

# table targets: EN lastword, check coverage in t2c
wb = openpyxl.load_workbook(G + r"\recipes.xlsx", read_only=True, data_only=True)
ws = wb["材料明细"]
rows = [r for r in ws.iter_rows(values_only=True)][1:]
tlast = Counter()
for r in rows:
    if not r or not r[0] or not r[8]: continue
    e = str(r[8]).strip()
    last = e.split()[-1] if e else ""
    tlast[last] += 1
P("\n== table target EN lastwords:", dict(tlast))
missing = [t for t in tlast if t not in t2c]
P("== lastwords NOT covered by META map:", missing)

# also material lastwords
mlast = Counter()
for r in rows:
    if not r or not r[0] or not r[7]: continue
    e = str(r[7]).strip()
    last = e.split()[-1] if e else ""
    mlast[last] += 1
P("\n== table material EN lastwords:", dict(mlast))
mmissing = [t for t in mlast if t not in t2c]
P("== material lastwords NOT covered:", mmissing)
OUT.close()
print("done")