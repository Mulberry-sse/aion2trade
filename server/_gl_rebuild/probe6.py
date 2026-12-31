# -*- coding: utf-8 -*-
import json, io, sys
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
R = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server"

bak = json.load(io.open(R + r"\data_craft_gl.json.bak", encoding="utf-8"))
for fld in ["craft_r","craft_n","craft_cat","craft_qr","craft_g","cn_fix","name_fix"]:
    d = bak.get(fld, {})
    print("== bak.%s  (count=%d)" % (fld, len(d)))
    for i,(k,v) in enumerate(d.items()):
        if i>=3: break
        print("   ", k, "=", json.dumps(v, ensure_ascii=False)[:200])

print()
twi = json.load(io.open(R + r"\data_inherit.json", encoding="utf-8"))
ir = twi.get("inherit_r", {}); inn = twi.get("inherit_n", {})
print("== TW inherit_r count=%d inherit_n count=%d" % (len(ir), len(inn)))
for i,(k,v) in enumerate(ir.items()):
    if i>=3: break
    print("   R", k, "=", json.dumps(v, ensure_ascii=False)[:250])
for i,(k,v) in enumerate(inn.items()):
    if i>=3: break
    print("   N", k, "=", json.dumps(v, ensure_ascii=False)[:200])