# -*- coding: utf-8 -*-
import json
import io
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
R = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server"
meta = json.load(io.open(os.path.expandvars(r"%TEMP%\glmeta.json"), encoding="utf-8"))
print("meta top keys:", list(meta.keys()))
items = meta.get("items", [])
print("item count:", len(items), "len of first:", len(items[0]))
for it in items:
    if str(it[0]) in ("110230013", "110230014", "110260023", "110260024", "310260017", "310260018"):
        print("FULL", json.dumps(it, ensure_ascii=False))

tw = json.load(io.open(R + r"\data_craft.json", encoding="utf-8"))
qr = tw.get("craft_qr", {})
for i in ["110230013", "110230014", "110260023", "110260024", "310260017", "310260018",
          "110230015", "110230094", "110220001", "110220021"]:
    print("TW qr", i, "=", qr.get(i))
# how many GL meta ids have a TW qr?
metas = {str(it[0]) for it in items}
withqr = [i for i in metas if i in qr]
print("meta ids:", len(metas), "with TW qr:", len(withqr))