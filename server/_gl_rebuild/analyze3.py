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
def lvl(i):
    it = mi.get(i)
    a = (it and it[5]) or []
    return a[0] if a else 0
def inmeta(i):
    return str(i) in mi

n2i = defaultdict(set)
for i, n in db.items():
    n2i[norm(html.unescape(n))].add(str(i))
for i, n in bak.get("craft_n", {}).items():
    n2i[norm(n)].add(str(i))
for rid, rec in cache.items():
    if rec.get("name"):
        n2i[norm(html.unescape(rec["name"]))].add(str(rid))

wb = openpyxl.load_workbook(G + r"\recipes.xlsx", read_only=True, data_only=True)
ws = wb["材料明细"]
rows = [r for r in ws.iter_rows(values_only=True)][1:]

# target EN -> set of factions
tfac = defaultdict(set)
for r in rows:
    if not r or not r[0]: continue
    fac, mode, tcn, bcn, mtype, mname, qty, men, ten = r[:9]
    tfac[ten].add(fac)

only_t = [t for t, f in tfac.items() if f == {"天族"}]
only_d = [t for t, f in tfac.items() if f == {"魔族"}]
both = [t for t, f in tfac.items() if len(f) == 2]
print("target factions: only天=%d only魔=%d both=%d" % (len(only_t), len(only_d), len(both)))

print("\n== ONLY-天族 targets (faction-locked?) with ID detail:")
for t in sorted(only_t)[:15]:
    c = sorted(n2i.get(norm(t), []))
    print("  ", t, [(i, "L%d" % lvl(i), twq.get(i), "M" if inmeta(i) else "-") for i in c])

print("\n== ONLY-魔族 targets:")
for t in sorted(only_d)[:15]:
    c = sorted(n2i.get(norm(t), []))
    print("  ", t, [(i, "L%d" % lvl(i), twq.get(i), "M" if inmeta(i) else "-") for i in c])

print("\n== BOTH-faction targets (sample):")
for t in sorted(both)[:10]:
    c = sorted(n2i.get(norm(t), []))
    print("  ", t, [(i, "L%d" % lvl(i), twq.get(i), "M" if inmeta(i) else "-") for i in c])

# Correlation test: TW qr vs level across ALL tw craft ids
print("\n== TW qr vs level correlation (tw items in GL meta):")
corr = defaultdict(lambda: defaultdict(int))
for i, q in twq.items():
    corr[q][lvl(i)] += 1
for q in corr:
    print("  qr=%s ->" % q, dict(corr[q]))