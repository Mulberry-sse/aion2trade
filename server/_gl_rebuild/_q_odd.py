# -*- coding: utf-8 -*-
"""排查10个NO CAT id + 抽查多底装表格行"""
import json, io, sys
from collections import defaultdict
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import openpyxl
R = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server"
G = R + r"\_gl_rebuild"
craft = json.load(io.open(R + r"\data_craft_gl.json", encoding="utf-8"))
inh = json.load(io.open(R + r"\data_inherit_gl.json", encoding="utf-8"))
twq = json.load(io.open(G + r"\tw_qr.json", encoding="utf-8"))
names = json.load(io.open(G + r"\item_names_full.json", encoding="utf-8-sig"))

odd = ["110120011","110220011","110320011","110420011","110520011",
       "110620011","110720011","110820011","110920011","115020011"]
print("== NOCAT id 身份 ==")
mat_use = defaultdict(list)
for k, e in craft["craft_r"].items():
    for mid, q in e["i"]:
        if str(mid) in odd:
            mat_use[str(mid)].append(("craft", k, q))
for k, e in inh["inherit_r"].items():
    if e.get("b") and str(e["b"]) in odd:
        mat_use[str(e["b"])].append(("inh-base", k, ""))
    for mid, q in e["i"]:
        if str(mid) in odd:
            mat_use[str(mid)].append(("inh-mat", k, q))
    for v in e.get("vs", []):
        if v.get("b") and str(v["b"]) in odd:
            mat_use[str(v["b"])].append(("inh-vs-base", k, ""))
for i in odd:
    print(i,
          "EN:", craft["craft_n"].get(i),
          "| CN_fix:", craft["cn_fix"].get(i),
          "| 是目标:", i in craft["craft_r"] or i in inh["inherit_r"],
          "| 用作材料:", mat_use.get(i, [])[:3], "共", len(mat_use.get(i, [])),
          "| qr:", twq.get(i))

print("\n== 表格中这些EN名的行(前2例) ==")
wb = openpyxl.load_workbook(G + r"\recipes.xlsx", read_only=True, data_only=True)
ws = wb["材料明细"]
shown = 0
for r in ws.iter_rows(values_only=True):
    if not r or not r[0]:
        continue
    ten = str(r[8] or "").strip()
    if ten in ("Noble Dragon Lord Greatsword",) and shown < 12:
        print("  行:", [str(x) if x is not None else "" for x in r[:9]])
        shown += 1
# 也找包含011系EN名的行: 材料英文名或目标英文名对应
print("\n== 目标EN为这10个odd之一? ==")
tset = set()
for r in ws.iter_rows(values_only=True):
    if r and r[0] and r[8]:
        tset.add(str(r[8]).strip())
print("  Noble Dragon Lord Greatsword in targets:", "Noble Dragon Lord Greatsword" in tset)