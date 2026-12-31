# -*- coding: utf-8 -*-
import json, io, os, re, sys, html
from collections import defaultdict
import opencc
import openpyxl

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
R = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server"
G = R + r"\_gl_rebuild"
OUT = io.open(G + r"\qr_report.txt", "w", encoding="utf-8")
def P(*a): OUT.write(" ".join(str(x) for x in a) + "\n")

cc = opencc.OpenCC("s2twp")
def s2t(s): return cc.convert(s) if s else s
def norm(s): return re.sub(r"[^a-z0-9]", "", (s or "").lower())
def ncn(s): return re.sub(r"\s+", "", (s or ""))
def unesc(s): return html.unescape(s) if s else s

db = json.load(io.open(G + r"\db_names.json", encoding="utf-8"))
cache = json.load(io.open(G + r"\a2h_cache.json", encoding="utf-8"))
tw = json.load(io.open(R + r"\data_craft.json", encoding="utf-8"))
meta = json.load(io.open(os.path.expandvars(r"%TEMP%\glmeta.json"), encoding="utf-8"))
mi = {str(it[0]): it for it in meta.get("items", [])}
twq = tw.get("craft_qr", {})
twn = {norm(unesc(v)): k for k, v in tw.get("craft_n", {}).items()}

# Are GL META ids present in TW craft_qr / craft_n?
P("== GL META id overlap with TW ==")
in_twq = sum(1 for i in mi if i in twq)
P("   META ids in TW craft_qr:", in_twq, "/", len(mi))
in_twn = sum(1 for i in mi if norm(unesc((db.get(i) or ''))) in twn)
P("   (sample) TW craft_qr keys sample:", list(twq.keys())[:5])

# For each table target, collect factions it appears in, and META ids via CN
wb = openpyxl.load_workbook(G + r"\recipes.xlsx", read_only=True, data_only=True)
ws = wb["材料明细"]
rows = [r for r in ws.iter_rows(values_only=True)][1:]
# target EN -> set of factions ; target CN
tfac = defaultdict(set); tcn = {}
for r in rows:
    if not r or not r[0] or not r[8]: continue
    tfac[str(r[8]).strip()].add(str(r[0]).strip())
    tcn[str(r[8]).strip()] = str(r[2]).strip() if r[2] else ""

cn2meta = defaultdict(list)
for iid, it in mi.items():
    cn2meta[ncn(s2t(tcn.get("_", ""))) ]  # placeholder
cn2meta = defaultdict(list)
for iid, it in mi.items():
    cn2meta[ncn(it[1])].append(iid)

# EN->ids
en2id = defaultdict(set)
for i, n in db.items():
    en2id[norm(unesc(n))].add(str(i))

P("\n== targets with MULTIPLE META ids (via CN or EN): id / META-lvl / TW-qr / cache-kr / table-factions ==")
seen = set()
for ten, facs in sorted(tfac.items()):
    ids = set()
    for i in cn2meta.get(ncn(s2t(tcn.get(ten, ""))), []):
        ids.add(i)
    for i in en2id.get(norm(ten), []):
        ids.add(i)
    ids = sorted(ids)
    meta_ids = [i for i in ids if i in mi]
    if len(meta_ids) >= 2:
        key = ten
        if key in seen: continue
        seen.add(key)
        P("  TARGET:", ten, "|", tcn.get(ten), "| factions:", sorted(facs))
        for i in meta_ids:
            lvl = mi[i][5][0] if mi[i][5] else ""
            P("      ", i, "lvl=", lvl, "tw_qr=", twq.get(i, "-"), "kr=", (cache.get(i) or {}).get("kr"), "dbEN=", db.get(i))
OUT.close()
print("done", len(seen))