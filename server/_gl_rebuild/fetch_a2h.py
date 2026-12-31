# -*- coding: utf-8 -*-
"""Fetch all aion2hub crafting pages; extract item EN name + direct-component (id, name, qty).

Cache to a2h_cache.json so rebuilds don't refetch.
"""
import concurrent.futures
import io
import json
import os
import re
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
URLS = os.path.expandvars(os.path.join(r"%TEMP%", "a2h_urls.txt"))
CACHE = os.path.join(HERE, "a2h_cache.json")

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
SCRIPT_RE = re.compile(r"<script[\s\S]*?</script>")
MARK_RE = re.compile(r"<!--\s*-->")
H1_RE = re.compile(r"<h1[^>]*>([\s\S]*?)</h1>")
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
LI_RE = re.compile(r"<li[^>]*>([\s\S]*?)</li>")
ICON_RE = re.compile(r"/api/icon/items/(\d+)")
ALT_RE = re.compile(r'alt="([^"]*?)\s+icon"')
SPAN_RE = re.compile(r'font-medium"[^>]*>([^<]+)</span>')
QTY_RE = re.compile(r"×([\d,]+)")
NAME_SUFFIX_RE = re.compile(r"\s*—\s*Crafting Recipe.*$")


def fetch(url):
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except Exception:
            if attempt == 2:
                return None
            time.sleep(2 * (attempt + 1))


def parse(url, page):
    rid = url.rstrip("/").rsplit("-", 1)[-1]
    body = SCRIPT_RE.sub("", page)
    body_nc = MARK_RE.sub("", body)
    rec = {"kr": "Not in the Global client" in page, "comps": []}
    m = H1_RE.search(body_nc)
    if m:
        nm = WS_RE.sub(" ", m.group(1)).strip()
        rec["name"] = NAME_SUFFIX_RE.sub("", nm).strip()
    i = body_nc.find("direct components")
    if i < 0:
        return rec
    j = body_nc.find("All base materials", i)
    sec = body_nc[i:j] if j > i else body_nc[i:]
    for chunk in LI_RE.findall(sec):
        mi = ICON_RE.search(chunk)
        if not mi:
            continue
        ms = SPAN_RE.search(chunk)
        ma = ALT_RE.search(chunk)
        name = ms.group(1).strip() if ms else (ma.group(1).strip() if ma else None)
        mq = QTY_RE.search(chunk, mi.end())
        rec["comps"].append([mi.group(1), name, int(mq.group(1).replace(",", "")) if mq else 1])
    return rec


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cache = {}
    if os.path.exists(CACHE):
        cache = json.load(io.open(CACHE, encoding="utf-8"))
    urls = [u.strip() for u in io.open(URLS, encoding="utf-8-sig") if u.strip()]
    todo = [u for u in urls if u.rsplit("-", 1)[-1] not in cache]
    print("total:", len(urls), "cached:", len(cache), "todo:", len(todo))

    def work(u):
        p = fetch(u)
        if p is None:
            return u, None
        return u, parse(u, p)

    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        futs = [ex.submit(work, u) for u in todo]
        for f in concurrent.futures.as_completed(futs):
            u, rec = f.result()
            done += 1
            if done % 100 == 0:
                print("progress:", done, "/", len(todo), flush=True)
                json.dump(cache, io.open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)
            if rec is None:
                continue
            rid = u.rstrip("/").rsplit("-", 1)[-1]
            cache[rid] = rec
    json.dump(cache, io.open(CACHE, "w", encoding="utf-8"), ensure_ascii=False)
    names = sum(1 for v in cache.values() if v.get("name"))
    comps = sum(len(v.get("comps", [])) for v in cache.values())
    print("done. pages:", len(cache), "with name:", names, "comp rows:", comps)


if __name__ == "__main__":
    main()