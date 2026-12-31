# -*- coding: utf-8 -*-
"""Fetch all /database/items pages; extract (id, EN name) from title attrs. Save db_names.json."""
import concurrent.futures
import io
import json
import os
import re
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "db_names.json")
UA = {"User-Agent": "Mozilla/5.0"}
PAIR_RE = re.compile(r'title="([^"]+)" href="/database/items/(\d+)"')


def get(u):
    for a in range(3):
        try:
            req = urllib.request.Request(u, headers=UA)
            return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
        except Exception:
            if a == 2:
                return None
            time.sleep(2 * (a + 1))


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    pairs = {}
    if os.path.exists(OUT):
        try:
            pairs = json.load(io.open(OUT, encoding="utf-8"))
        except Exception:
            pairs = {}

    def work(k):
        s = get("https://aion2hub.com/database/items?page=%d" % k)
        return s

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        futs = {ex.submit(work, k): k for k in range(1, 241)}
        done = 0
        for f in concurrent.futures.as_completed(futs):
            k = futs[f]
            done += 1
            s = f.result()
            if s is None:
                print("fetch fail page", k, flush=True)
                continue
            m = PAIR_RE.findall(s)
            if m:
                for nm, rid in m:
                    pairs[rid] = nm
            if done % 20 == 0:
                print("progress", done, "total", len(pairs), flush=True)
    json.dump(pairs, io.open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
    print("saved", len(pairs))


if __name__ == "__main__":
    main()