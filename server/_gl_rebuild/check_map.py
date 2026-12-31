# -*- coding: utf-8 -*-
"""Check name->ID coverage: shugo names vs backup craft_n vs a2h url slugs."""
import io
import json
import os
import re
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
BAK = os.path.join(HERE, "..", "data_craft_gl.json.bak")
URLS = os.path.expandvars(os.path.join(r"%TEMP%", "a2h_urls.txt"))


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    recs = json.load(io.open(os.path.join(HERE, "shugo_recipes.json"), encoding="utf-8"))
    bak = json.load(io.open(BAK, encoding="utf-8"))
    cn = bak.get("craft_n", {})
    by_name = defaultdict(list)
    for r in recs:
        by_name[r["name"]].append(r)
    print("shugo uniq names:", len(by_name))

    # backup name -> ids
    bak_name2id = defaultdict(list)
    for rid, nm in cn.items():
        bak_name2id[norm(nm)].append(rid)

    # slug -> id
    slug2id = {}
    for u in io.open(URLS, encoding="utf-8-sig"):
        u = u.strip()
        if not u:
            continue
        last = u.rstrip("/").rsplit("/", 1)[-1]
        rid = last.rsplit("-", 1)[-1]
        slug = last[: -(len(rid) + 1)]
        slug2id.setdefault(norm(slug.replace("-", " ")), []).append(rid)
    print("slug dict:", len(slug2id), "backup names:", len(bak_name2id))

    cov_b = cov_s = 0
    miss = []
    multi = []
    for nm in sorted(by_name):
        k = norm(nm)
        ib = bak_name2id.get(k, [])
        islg = slug2id.get(k, [])
        if ib:
            cov_b += 1
        elif islg:
            cov_s += 1
        else:
            miss.append(nm)
        if len(ib) > 1 or len(islg) > 1:
            multi.append((nm, ib, islg))
    print("covered by backup craft_n:", cov_b, " by slug only:", cov_s, " missing:", len(miss))
    print("missing sample:", miss[:25])
    print("multi-id names:", len(multi))
    for m in multi[:15]:
        print("  MULTI", m)


if __name__ == "__main__":
    main()