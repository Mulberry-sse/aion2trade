# -*- coding: utf-8 -*-
"""Generate data_craft_gl.json + data_inherit_gl.json from aion2hub.com crafting-calculator pages.

Parse rules (all verified against live pages 2026-12-30):
  - KR-exclusive page  <=> HTML contains "Not in the Global client" (global pages: 0 hits)
  - grade:   Grade: <span ...>Heroic</span>   (Heroic -> Legend, GL META uses Legend)
  - yield:   text "Yield per craft: N"        (default 1)
  - combo:   text "procs with a N% chance"    -> cp = N*100, c = 1
  - mats:    section between "direct components" h2 and "All base materials" h2;
             each <li>: first /api/icon/items/<id> + first x<N> after it
  - gold:    borrowed from TW data_craft.json (frontend ignores CRAFT_R.gold anyway)
  - cat:     TW craft_cat -> GL META it[2] -> ID prefix heuristic
  - cn_fix:  item_names_full.json for ids NOT in GL META (META wins in frontend anyway)
"""
import concurrent.futures
import html as htmllib
import json
import os
import re
import sys
import time
import urllib.request

TEMP = os.path.expandvars(r"%TEMP%")
SRV = os.path.join(os.path.dirname(os.path.abspath(__file__)))
WS = os.path.dirname(SRV)

URLS_FILE = os.path.join(TEMP, "a2h_urls.txt")
TW_CRAFT = os.path.join(SRV, "data_craft.json")
GL_META = os.path.join(TEMP, "glmeta.json")
NAMES_FULL = os.path.join(os.path.dirname(WS), "_archive", "data", "item_names_full.json")
OUT_CRAFT = os.path.join(SRV, "data_craft_gl.json")
OUT_INHERIT = os.path.join(SRV, "data_inherit_gl.json")
RESULT_LOG = os.path.join(TEMP, "craft_gl_result.json")

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

SCRIPT_RE = re.compile(r"<script[\s\S]*?</script>")
MARK_RE = re.compile(r"<!--\s*-->")
TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
ICON_RE = re.compile(r"/api/icon/items/(\d+)")
QTY_RE = re.compile(r"\u00d7([\d,]+)")  # ×N
GRADE_RE = re.compile(r"Grade:\s*<span[^>]*>([A-Za-z]+)</span>")
YIELD_RE = re.compile(r"Yield per craft:\s*(\d+)")
COMBO_ANCHOR = "combo craft:"          # block header present on byCombo items only
COMBO_PCT_RE = re.compile(r"(\d+)% chance")
H1_RE = re.compile(r"<h1[^>]*>([\s\S]*?)</h1>")
NAME_SUFFIX_RE = re.compile(r"\s*\u2014\s*Crafting Recipe.*$")  # "— Crafting Recipe & Materials"

GRADE_MAP = {"Heroic": "Legend"}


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


def to_text(body_nc):
    t = TAG_RE.sub(" ", body_nc)
    t = htmllib.unescape(t)
    return WS_RE.sub(" ", t)


def parse(url, page):
    rid = url.rstrip("/").rsplit("-", 1)[-1]
    if not rid.isdigit() or len(rid) != 9:
        return {"kind": "badurl", "url": url}
    body = SCRIPT_RE.sub("", page)
    body_nc = MARK_RE.sub("", body)
    text = to_text(body_nc)
    rec = {"kind": "item", "id": rid, "url": url}

    m = H1_RE.search(body_nc)
    if m:
        nm = WS_RE.sub(" ", htmllib.unescape(TAG_RE.sub("", m.group(1)))).strip()
        rec["name"] = NAME_SUFFIX_RE.sub("", nm).strip()

    m = GRADE_RE.search(body_nc)
    if m:
        g = m.group(1)
        rec["grade"] = GRADE_MAP.get(g, g)
        rec["grade_raw"] = g

    m = YIELD_RE.search(text)
    rec["q"] = int(m.group(1)) if m else 1

    ci = text.find(COMBO_ANCHOR)
    if ci >= 0:
        m = COMBO_PCT_RE.search(text, ci)
        if m:
            rec["cp"] = int(m.group(1)) * 100
            rec["c"] = 1
        else:
            rec["cp"] = 0
            rec["c"] = 1
            rec["combo_no_pct"] = True
    else:
        rec["cp"] = 0
        rec["c"] = 0

    # direct components section
    i = body_nc.find("direct components")
    if i < 0:
        rec["kind"] = "no_section"
        return rec
    j = body_nc.find("All base materials", i)
    if j < 0:
        j = body_nc.find("<h2", i + 10)
    sec = body_nc[i:j] if j > i else body_nc[i:]
    rec["n_sections"] = body_nc.count("direct components")
    mats = []
    for chunk in sec.split("<li")[1:]:
        mi = ICON_RE.search(chunk)
        if not mi:
            continue
        mq = QTY_RE.search(chunk, mi.end())
        mats.append([mi.group(1), int(mq.group(1).replace(",", "")) if mq else 1])
    rec["mats"] = mats
    if not mats:
        rec["kind"] = "no_mats"
    return rec


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    urls = [u.strip() for u in open(URLS_FILE, encoding="utf-8-sig") if u.strip()]
    print("urls:", len(urls))
    tw = json.load(open(TW_CRAFT, encoding="utf-8"))
    tw_r = tw.get("craft_r", {})
    tw_cat = tw.get("craft_cat", {})
    tw_nf = tw.get("name_fix", {})
    meta = json.load(open(GL_META, encoding="utf-8"))
    meta_items = meta.get("items", [])
    meta_cat = {}
    meta_ids = set()
    for it in meta_items:
        meta_ids.add(str(it[0]))
        if len(it) > 2 and it[2]:
            meta_cat[str(it[0])] = it[2]
    names_full = json.load(open(NAMES_FULL, encoding="utf-8"))

    results = {}
    stats = {"total": len(urls), "kr": 0, "item": 0, "fetchfail": [], "badurl": 0,
             "no_section": [], "no_mats": [], "multi_section": [], "combo_no_pct": []}
    done = 0

    def work(url):
        page = fetch(url)
        if page is None:
            return url, {"kind": "fetchfail", "url": url}
        if "Not in the Global client" in page:
            return url, {"kind": "kr"}
        return url, parse(url, page)

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        futs = [ex.submit(work, u) for u in urls]
        for f in concurrent.futures.as_completed(futs):
            url, rec = f.result()
            results[url] = rec
            done += 1
            if done % 100 == 0:
                print("progress:", done, "/", len(urls), flush=True)

    craft_r, craft_n, craft_g, craft_cat, cn_fix, name_fix = {}, {}, {}, {}, {}, {}
    for url, rec in results.items():
        k = rec["kind"]
        if k == "kr":
            stats["kr"] += 1
        elif k == "fetchfail":
            stats["fetchfail"].append(url)
        elif k == "badurl":
            stats["badurl"] += 1
        else:
            stats["item"] += 1
            rid = rec["id"]
            if "name" in rec:
                craft_n[rid] = rec["name"]
            if "grade" in rec:
                craft_g[rid] = rec["grade"]
            if rec.get("n_sections", 1) > 1:
                stats["multi_section"].append(rid)
            if k == "no_section":
                stats["no_section"].append(rid)
                continue
            if k == "no_mats":
                stats["no_mats"].append(rid)
                continue
            if rec.get("combo_no_pct"):
                stats["combo_no_pct"].append(rid)
            mats = rec["mats"]
            craft_r[rid] = {
                "i": mats,
                "q": rec["q"],
                "cp": rec["cp"],
                "c": rec["c"],
                "gold": (tw_r.get(rid, {}).get("gold") or 0),
            }
            # category
            if rid in tw_cat and tw_cat[rid]:
                craft_cat[rid] = tw_cat[rid]
            elif rid in meta_cat:
                craft_cat[rid] = meta_cat[rid]
            else:
                p = rid[0]
                craft_cat[rid] = {"1": "武器", "2": "防具", "3": "飾品", "5": "消耗品"}.get(p, "")
            # chinese name: fallback for EVERY recipe id (frontend: META wins anyway;
            # cn_fix covers items missing from both TW and GL META, e.g. main nav on TW)
            if rid not in cn_fix:
                nm = names_full.get(rid)
                if nm:
                    cn_fix[rid] = nm
            if rid in tw_nf:
                name_fix[rid] = tw_nf[rid]

    # chinese name fallback for material ids too (materials are not recipe keys)
    for _rid, _v in craft_r.items():
        for _mk, _q in _v.get("i", []):
            _mk = str(_mk)
            if _mk not in cn_fix and _mk in names_full:
                cn_fix[_mk] = names_full[_mk]

    # ---- cross-check vs TW ----
    shared = set(craft_r) & set(tw_r)
    same_mats = 0
    diff_samples = []
    for rid in sorted(shared):
        a = sorted((str(x), y) for x, y in craft_r[rid]["i"])
        b = sorted((str(x), y) for x, y in tw_r[rid].get("i", []))
        if a == b:
            same_mats += 1
        elif len(diff_samples) < 8:
            diff_samples.append({"id": rid, "name": craft_n.get(rid, ""), "gl": a, "tw": b})
    q_diff = [(rid, craft_r[rid]["q"], tw_r[rid].get("q")) for rid in shared
              if craft_r[rid]["q"] != (tw_r[rid].get("q") or 1)][:10]
    grade_dist = {}
    for g in craft_g.values():
        grade_dist[g] = grade_dist.get(g, 0) + 1
    cp_dist = {}
    for v in craft_r.values():
        k2 = "cp%s/c%d" % (v["cp"], v["c"])
        cp_dist[k2] = cp_dist.get(k2, 0) + 1
    cat_dist = {}
    for v in craft_cat.values():
        cat_dist[v or "(empty)"] = cat_dist.get(v or "(empty)", 0) + 1

    out = {
        "craft_r": craft_r,
        "craft_n": craft_n,
        "craft_cat": craft_cat,
        "craft_qr": {},
        "craft_g": craft_g,
        "cn_fix": cn_fix,
        "name_fix": name_fix,
    }
    with open(OUT_CRAFT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    with open(OUT_INHERIT, "w", encoding="utf-8") as f:
        json.dump({"inherit_r": {}, "inherit_n": {}}, f, ensure_ascii=False, separators=(",", ":"))

    log = {
        "stats": {k: v for k, v in stats.items() if k != "fetchfail"},
        "fetchfail_n": len(stats["fetchfail"]),
        "fetchfail": stats["fetchfail"][:20],
        "craft_r_n": len(craft_r),
        "craft_n_n": len(craft_n),
        "craft_g_n": len(craft_g),
        "craft_cat_n": len(craft_cat),
        "cn_fix_n": len(cn_fix),
        "name_fix_n": len(name_fix),
        "shared_with_tw": len(shared),
        "same_mats": same_mats,
        "diff_samples": diff_samples,
        "q_diff": q_diff,
        "grade_dist": grade_dist,
        "cp_dist": cp_dist,
        "cat_dist": cat_dist,
        "sizes": {"craft": os.path.getsize(OUT_CRAFT), "inherit": os.path.getsize(OUT_INHERIT)},
    }
    with open(RESULT_LOG, "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=1)
    print(json.dumps(log, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()