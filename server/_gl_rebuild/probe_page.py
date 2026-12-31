# -*- coding: utf-8 -*-
import io
import os
import re
import sys
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")

urls = {}
for line in io.open(os.path.expandvars(r"%TEMP%\a2h_urls.txt"), encoding="utf-8-sig"):
    line = line.strip()
    if line:
        urls[line.rsplit("-", 1)[-1]] = line
for iid in ["110230013", "110230014", "110260023", "110260024"]:
    url = urls[iid]
    try:
        p = fetch(url)
    except Exception as e:
        print(iid, "FETCH FAIL", e)
        continue
    body = re.sub(r"<script[\s\S]*?</script>", "", p)
    body = re.sub(r"<[^>]+>", " ", body)
    body = re.sub(r"\s+", " ", body)
    print("=====", iid, "len", len(p))
    for kw in ["Level", "Faction", "Elyos", "Asmo", "Balaur", "not equippable", "Requires"]:
        for m in re.finditer(re.escape(kw), body):
            s = max(0, m.start() - 60)
            print("   [%s] ...%s..." % (kw, body[s:m.end() + 80]))
            break