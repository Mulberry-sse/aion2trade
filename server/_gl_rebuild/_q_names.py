# -*- coding: utf-8 -*-
import json, io, os

p = "/opt/th/item_names_full.json"
d = json.load(io.open(p, encoding="utf-8"))
print("type:", type(d).__name__, "len:", len(d))
if isinstance(d, dict):
    print("sample:", list(d.items())[:5])
    # 天龍王 / 魔龍王 hits
    for pat in ["天龍王", "魔龍王", " Celestial", "Celestial Dragon", "Demonic Dragon"]:
        hits = [(k, v) for k, v in d.items() if pat.strip() in str(v)]
        print("pat %r hits: %d" % (pat, len(hits)), hits[:6])
    # 龍王 all lines summary
    from collections import Counter
    c = Counter()
    for k, v in d.items():
        s = str(v)
        if "龍王" in s:
            c[s.replace("閃耀的", "")] += 1
    print("dragon-lord name counts:", dict(c))
else:
    print("sample:", d[:5])

# load_names source check
src = io.open("/opt/th/th_dashboard.py", encoding="utf-8").read()
i = src.find("def load_names")
print("=== load_names ===")
print(src[i:i+400])