# -*- coding: utf-8 -*-
import urllib.request
import re
import sys

UA = {"User-Agent": "Mozilla/5.0"}


def get(u):
    req = urllib.request.Request(u, headers=UA)
    return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")


sys.stdout.reconfigure(encoding="utf-8", errors="replace")
d = get("https://aion2hub.com/database/items")
i = d.find("/database/items/100130001")
print("ctx1:", d[i - 300:i + 500])
for q in ["Ancient Spirit", "Spiritstone", "search", "Search", "filter", "page="]:
    print(q, "->", d.find(q))