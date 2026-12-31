# -*- coding: utf-8 -*-
import json, urllib.request
req = urllib.request.Request("http://127.0.0.1:8787/api/gl/meta")
d = json.load(urllib.request.urlopen(req, timeout=30))
print("top keys:", list(d.keys())[:10])
items = d.get("items")
print("items type:", type(items), "len:", len(items) if items is not None else None)
if isinstance(items, list):
    for it in items[:5]:
        print(json.dumps(it, ensure_ascii=False)[:300])