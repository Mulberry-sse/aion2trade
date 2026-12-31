# -*- coding: utf-8 -*-
import json
import io
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
s = io.open(r"C:\Users\Administrator\Documents\Strata\Workspace\%TEMP%\shugo_craft.html", encoding="utf-8", errors="replace").read()
for t in ["Celestial Dragon Lord Bow</strong>", "Dark Dragon Lord Boots</strong>"]:
    i = s.find(t)
    print("==", t)
    print(re.sub(r"<[^>]+>", "", s[i - 100:i + 700]).replace("\n", " ")[:800])
    print()

bak = json.load(io.open(r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server\data_craft_gl.json.bak", encoding="utf-8"))
cache = json.load(io.open(r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server\_gl_rebuild\a2h_cache.json", encoding="utf-8"))
meta = json.load(io.open(r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server\_gl_rebuild\..\..\..\%TEMP%\glmeta.json", encoding="utf-8")) if False else None
import os
meta = json.load(io.open(os.path.expandvars(r"%TEMP%\glmeta.json"), encoding="utf-8"))
mi = {str(it[0]): it for it in meta.get("items", [])}
for rid in ["110430087", "110430106", "210630020", "210630112", "210630013", "110420011"]:
    v = bak["craft_r"].get(rid)
    print(rid, "bak_n=", bak["craft_n"].get(rid), "bak_i=", v["i"] if v else None, "q=", v.get("q") if v else None)
    it = mi.get(rid)
    print("   meta:", it[1] if it else "MISSING", "lvl=", it[5][0] if it and len(it) > 5 and it[5] else "?")
    c = cache.get(rid)
    print("   cache:", (c or {}).get("name"), (c or {}).get("comps"))