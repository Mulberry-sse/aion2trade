# -*- coding: utf-8 -*-
"""One-shot: extend cn_fix in data_craft_gl.json with official zh names
(item_names_full.json) for every recipe key + material id not yet covered."""
import json, os, sys

SRV = os.path.dirname(os.path.abspath(__file__))
WS = os.path.dirname(SRV)
CRAFT = os.path.join(SRV, "data_craft_gl.json")
NAMES = os.path.join(WS, "..", "_archive", "data", "item_names_full.json")

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
d = json.load(open(CRAFT, encoding="utf-8"))
names = json.load(open(NAMES, encoding="utf-8"))
cn = d["cn_fix"]
before = len(cn)

ids = set(str(k) for k in d["craft_r"].keys())
for v in d["craft_r"].values():
    for pr in v.get("i", []):
        ids.add(str(pr[0]))

added, still_missing = 0, []
for k in sorted(ids):
    if k not in cn:
        nm = names.get(k)
        if nm:
            cn[k] = nm
            added += 1
        else:
            still_missing.append(k)

with open(CRAFT, "w", encoding="utf-8") as f:
    json.dump(d, f, ensure_ascii=False, separators=(",", ":"))

print("ids checked:", len(ids))
print("cn_fix: %d -> %d (+%d)" % (before, len(cn), added))
print("still missing zh name:", len(still_missing), still_missing[:15])
print("sample:", [(k, cn[k]) for k in ("110230021", "630554007", "110730102") if k in cn])
print("size:", os.path.getsize(CRAFT))