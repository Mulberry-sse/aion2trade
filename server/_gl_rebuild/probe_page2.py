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
    p = fetch(urls[iid])
    body = re.sub(r"<script[\s\S]*?</script>", "", p)
    body = re.sub(r"<style[\s\S]*?</style>", "", body)
    # find h1
    m = re.search(r"<h1[^>]*>", body)
    if not m:
        print(iid, "no h1"); continue
    seg = body[m.end():m.end() + 6000]
    seg = re.sub(r"<[^>]+>", " ", seg)
    seg = re.sub(r"\s+", " ", seg)
    print("=====", iid)
    print(seg[:1200])
    print()