# -*- coding: utf-8 -*-
import json, io, sys
from collections import defaultdict
import openpyxl
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
G = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server\_gl_rebuild"
wb = openpyxl.load_workbook(G + r"\recipes.xlsx", read_only=True, data_only=True)
ws = wb["材料明细"]
rows = [r for r in ws.iter_rows(values_only=True)][1:]
OUT = io.open(G + r"\shine_report.txt", "w", encoding="utf-8")

groups = defaultdict(list)
for r in rows:
    if not r or not r[0]: continue
    groups[(str(r[0]).strip(), str(r[1]).strip(), str(r[8]).strip(), str(r[2]).strip() if r[2] else "")].append(r)

shine_t = {}
mode_cnt = defaultdict(int)
for (fac, mode, ten, tcn), rs in groups.items():
    is_shine = ("Splendent" in ten) or ("閃耀" in tcn) or ("闪耀" in tcn)
    mode_cnt[(mode, is_shine)] += 1
    if is_shine:
        shine_t[(fac, mode, ten)] = tcn

OUT.write("== group counts by (mode, is_shine) ==\n")
for k2, v in sorted(mode_cnt.items()):
    OUT.write("  %s = %d\n" % (k2, v))
OUT.write("\n== shine targets (%d) ==\n" % len(shine_t))
for (fac, mode, ten), tcn in sorted(shine_t.items()):
    OUT.write("  %s | %s | %s | %s\n" % (fac, mode, ten, tcn))

# do normal + shine versions of same line coexist?
norm = set()
for (fac, mode, ten, tcn), rs in groups.items():
    if not (("Splendent" in ten) or ("闪耀" in tcn)):
        norm.add((fac, ten.replace("Splendent ", "").strip()))
both = [(fac, ten) for (fac, mode, ten) in shine_t if (fac, ten.replace("Splendent ", "").strip()) in norm or any(ten == n2 for n2 in [x[1] for x in norm])]
OUT.write("\n== shine targets whose normal version also exists (%d) ==\n" % len(both))
for b in sorted(set(both)):
    OUT.write("  %s\n" % (b,))
OUT.close()
print("done")