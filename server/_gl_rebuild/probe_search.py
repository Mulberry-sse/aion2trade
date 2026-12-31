# -*- coding: utf-8 -*-
import urllib.request
import re
import sys

UA = {"User-Agent": "Mozilla/5.0"}


def get(u):
    try:
        req = urllib.request.Request(u, headers=UA)
        return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
    except Exception as e:
        return "ERR " + str(e)


sys.stdout.reconfigure(encoding="utf-8", errors="replace")
s = get("https://aion2hub.com/sitemap.xml")
print("sitemap len", len(s))
print("head:", s[:200].replace("\n", " "))
print("item urls:", len(re.findall(r"/database/items/(\d+)", s)))
print("other url patterns:", sorted(set(re.findall(r"<loc>([^<]+)</loc>", s)))[:10])

d = get("https://aion2hub.com/database/items")
apis = sorted(set(re.findall(r"api/[a-zA-Z0-9_/\-]+", d)))
print("api paths:", apis[:40])
m = re.findall(r"<a[^>]*href=\"([^\"]+)\"[^>]*>([^<]{2,40})</a>", d)
print("links sample:", m[:20])