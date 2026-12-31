# -*- coding: utf-8 -*-
import json, io, os, re, sys, html
from collections import defaultdict
import opencc
import openpyxl

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
R = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server"
G = R + r"\_gl_rebuild"
OUT = io.open(G + r"\cn_match_report.txt", "w", encoding="utf-8")
def P(*a): OUT.write(" ".join(str(x) for x in a) + "\n")

cc = opencc.OpenCC("s2twp")
def s2t(s): return cc.convert(s) if s else s
def ncn(s): return re.sub(r"\s+", "", (s or ""))  # normalize CN (strip spaces)

meta = json.load(io.open(os.path.expandvars(r"%TEMP%\glmeta.json"), encoding="utf-8"))
mi = {str(it[0]): it for it in meta.get("items", [])}

# META cn_name -> ids ; also 龍王 items
cn2meta = defaultdict(list)
for iid, it in mi.items():
    cn2meta[ncn(it[1])].append(iid)
P("== META items with 龍王 in name:")
dl = [(iid, it[1], it[4], (it[5][0] if it[5] else "")) for iid, it in mi.items() if "龍王" in (it[1] or "")]
for x in sorted(dl, key=lambda z: z[1]): P("   ", x)
P("   total 龍王 in META:", len(dl))

# table targets: CN + EN
wb = openpyxl.load_workbook(G + r"\recipes.xlsx", read_only=True, data_only=True)
ws = wb["材料明细"]
rows = [r for r in ws.iter_rows(values_only=True)][1:]
pairs = {}
for r in rows:
    if not r or not r[0]: continue
    tcn, ten = r[2], r[8]
    if ten: pairs[str(ten).strip()] = str(tcn).strip() if tcn else ""

P("\n== unique targets:", len(pairs))
matched = 0; unmatched = []
for en, cn in sorted(pairs.items()):
    cnT = ncn(s2t(cn))
    ids = cn2meta.get(cnT, [])
    if ids: matched += 1
    else: unmatched.append((en, cn, cnT))
P("CN-name matched to META:", matched, " unmatched:", len(unmatched))
P("\n== unmatched targets (CN not in META):")
for u in unmatched[:60]: P("   ", u)

# For matched ones, check if the CN maps to 1 or 2 ids (faction split)
P("\n== matched targets mapping to >1 META id (faction/level split) - sample:")
cnt = 0
for en, cn in sorted(pairs.items()):
    cnT = ncn(s2t(cn))
    ids = cn2meta.get(cnT, [])
    if len(ids) > 1:
        cnt += 1
        if cnt <= 20:
            det = [(i, mi[i][4], mi[i][5][0] if mi[i][5] else "") for i in ids]
            P("   ", en, cn, "->", det)
P("   total multi-id CN matches:", cnt)
OUT.close()
print("done")