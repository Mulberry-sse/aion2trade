# -*- coding: utf-8 -*-
"""验证 build_gl2 输出: 结构抽查 + 手镯t=false排查 + 全部不可交易id去重清单"""
import json, io, sys
from collections import defaultdict
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
R = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server"
G = R + r"\_gl_rebuild"

craft = json.load(io.open(R + r"\data_craft_gl.json", encoding="utf-8"))
inh = json.load(io.open(R + r"\data_inherit_gl.json", encoding="utf-8"))
names = json.load(io.open(G + r"\item_names_full.json", encoding="utf-8-sig"))
cat = json.load(io.open(G + r"\item_catalog.json", encoding="utf-8")).get("items", {})

def nm(i):
    return names.get(str(i), "?")

print("== 结构统计 ==")
print("craft_r:", len(craft["craft_r"]), " craft_n:", len(craft["craft_n"]), " cn_fix:", len(craft["cn_fix"]),
      " craft_cat:", len(craft["craft_cat"]), " craft_qr:", len(craft["craft_qr"]), " craft_g:", len(craft["craft_g"]))
print("inherit_r:", len(inh["inherit_r"]), " inherit_n:", len(inh["inherit_n"]))
vs_n = sum(1 for v in inh["inherit_r"].values() if v.get("vs"))
print("带vs条目:", vs_n)

print("\n== 抽查1: 真龍王弓 110430015 craft_r ==")
e = craft["craft_r"].get("110430015")
if e:
    print(json.dumps(e, ensure_ascii=False)[:400])
    for mid, q in e["i"]:
        print("  材料", mid, nm(mid), "x", q, " [cat t=", (cat.get(mid) or {}).get("t"), "]")

print("\n== 抽查2: 應龍王弓 110420001 inherit_r(多底装) ==")
e = inh["inherit_r"].get("110420001")
if e:
    print("主:", json.dumps(e, ensure_ascii=False)[:300])
    print("底装:", e["b"], nm(e["b"]), " t=", (cat.get(e["b"]) or {}).get("t"))
    for v in e.get("vs", []):
        print("vs底装:", v["b"], nm(v["b"]), " 材料数:", len(v["i"]))
    print("inherit_n:", inh["inherit_n"].get("110420001"))
    print("craft_qr:", craft["craft_qr"].get("110420001"), " craft_g:", craft["craft_g"].get("110420001"))

print("\n== 抽查3: 閃耀的真龍王巨劍(應在META?) ==")
for k in ["110130017", "110130015"]:
    print(k, nm(k), "in craft_r:", k in craft["craft_r"], "in inherit_r:", k in inh["inherit_r"],
          "inherit_n:", inh["inherit_n"].get(k))

print("\n== 手镯排查: item_names 中同名手镯的所有id ==")
for probe in ["清晨", "朝圣者", "微风", "追赶者", "解放者", "昔日佣兵团长"]:
    hits = [(i, n) for i, n in names.items() if probe in str(n)]
    for i, n in sorted(hits):
        c = cat.get(str(i)) or {}
        print(" ", probe, "->", i, n, "t=", c.get("t"), "g=", c.get("g"), "c2=", c.get("c2"))

print("\n== 全部不可交易id(去重, 出现在最终数据中) ==")
allids = set()
for k, e in craft["craft_r"].items():
    allids.add(k)
    for mid, q in e["i"]:
        allids.add(str(mid))
for k, e in inh["inherit_r"].items():
    allids.add(k)
    if e.get("b"):
        allids.add(str(e["b"]))
    for mid, q in e["i"]:
        allids.add(str(mid))
    for v in e.get("vs", []):
        if v.get("b"):
            allids.add(str(v["b"]))
        for mid, q in v["i"]:
            allids.add(str(mid))
notrad = defaultdict(int)
for i in allids:
    c = cat.get(i)
    if c and c.get("t") is False:
        notrad[i] += 1
print("数据中id总数:", len(allids), " 其中t=false:", len(notrad))
for i in sorted(notrad):
    print("  NOTRAD", i, nm(i), "g=", (cat.get(i) or {}).get("g"))
nocat = [i for i in allids if i not in cat]
print("不在目录(t未知):", len(nocat))
for i in sorted(nocat)[:20]:
    print("  NOCAT", i, nm(i))