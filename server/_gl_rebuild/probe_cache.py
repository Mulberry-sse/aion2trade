# -*- coding: utf-8 -*-
import json
import io
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
G = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server\_gl_rebuild"
cache = json.load(io.open(G + r"\a2h_cache.json", encoding="utf-8"))
for i in ["110260023", "110260024", "110230013", "110230014", "110230092", "110230093",
          "110230015", "110230094", "110220001", "110220021", "610530001"]:
    r = cache.get(i)
    if r is None:
        print(i, "NO CACHE")
        continue
    r2 = dict(r)
    comps = r2.pop("comps", None)
    print(i, {k: (v if not isinstance(v, (list, dict)) else f"<{type(v).__name__} len={len(v)}>") for k, v in r2.items()}, "comps:", len(comps) if comps else 0)