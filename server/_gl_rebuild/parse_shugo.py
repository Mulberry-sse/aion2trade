# -*- coding: utf-8 -*-
"""Parse shugo.gg crafting page HTML into structured recipe records."""
import io
import json
import os
import re
import sys
from collections import defaultdict

SRC = r"C:\Users\Administrator\Documents\Strata\Workspace\%TEMP%\shugo_craft.html"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shugo_recipes.json")

REC_RE = re.compile(
    r"^\s*(?P<name>.+?)\s*(?:×(?P<q>\d+))?\s*\(mastery (?P<mas>\d+)"
    r"(?:,\s*(?P<lo>[\d.]+)–(?P<hi>[\d.]+)% success)?\):\s*(?P<mats>.*)$"
)
MAT_RE = re.compile(r"(?P<n>.+?)\s*×(?P<q>[\d,]+)")


def strip_tags(t):
    t = re.sub(r"<[^>]+>", "", t)
    t = (t.replace("&#215;", "×").replace("&amp;", "&").replace("&#8211;", "–")
         .replace("&quot;", '"').replace("&#39;", "'").replace("&#39;", "'"))
    return t.strip()


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    s = io.open(SRC, encoding="utf-8", errors="replace").read()
    parts = re.split(r"<h[23][^>]*>([^<]+)</h[23]>", s)
    recs = []
    nomatch = []
    for i in range(1, len(parts), 2):
        head = parts[i].strip()
        body = parts[i + 1]
        for t in re.findall(r"<li>(.*?)</li>", body, re.S):
            t2 = strip_tags(t)
            m = REC_RE.match(t2)
            if not m:
                nomatch.append(t2[:150])
                continue
            mats = []
            for mm in MAT_RE.finditer(m.group("mats")):
                mats.append([mm.group("n").strip(), int(mm.group("q").replace(",", ""))])
            recs.append({
                "disc": head,
                "name": m.group("name").strip(),
                "q": int(m.group("q")) if m.group("q") else 1,
                "mas": int(m.group("mas")),
                "lo": float(m.group("lo")) if m.group("lo") else None,
                "hi": float(m.group("hi")) if m.group("hi") else None,
                "mats": mats,
            })
    print("parsed:", len(recs), "nomatch:", len(nomatch))
    for n in nomatch[:10]:
        print("NOMATCH:", n)
    by = defaultdict(list)
    for r in recs:
        by[r["name"]].append(r)
    diff = 0
    for nm, rs in by.items():
        sig = {tuple(sorted((x, y) for x, y in r["mats"])) for r in rs}
        if len(sig) > 1:
            diff += 1
            if diff <= 10:
                print("==", nm)
                for x in rs:
                    print("   ", x["disc"], "q%d" % x["q"], x["mats"])
    print("names:", len(by), "with-diff-mats:", diff)
    with io.open(OUT, "w", encoding="utf-8") as f:
        json.dump(recs, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()