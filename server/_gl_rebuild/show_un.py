# -*- coding: utf-8 -*-
import json
import io
import sys
from collections import Counter

d = json.load(io.open(r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server\_gl_rebuild\rebuild_log.json", encoding="utf-8"))
un = d["flags"]["unassigned"]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
c = Counter(x["why"] for x in un)
print(c)
for x in un[:15]:
    print(x["name"], "|", x["why"], "| cands:", x.get("cands"), "| q:", x.get("q"), "| mats:", x.get("mats"))
names = sorted({x["name"] for x in un})
print("distinct names:", len(names))
print(names[:60])