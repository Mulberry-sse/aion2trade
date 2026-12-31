# -*- coding: utf-8 -*-
import json
import io
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
tw = json.load(io.open(r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server\data_craft.json", encoding="utf-8"))
tr = tw.get("craft_r", tw)
names = tw.get("craft_n", {})
for rid in ["110430087", "110430106", "210630020", "210630112", "110430096", "110430015"]:
    v = tr.get(rid)
    print(rid, names.get(rid), "->", json.dumps(v, ensure_ascii=False)[:300] if v else "ABSENT")