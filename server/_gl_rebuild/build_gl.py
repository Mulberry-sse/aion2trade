# -*- coding: utf-8 -*-
"""Rebuild data_craft_gl.json from shugo.gg recipes (authoritative) + aion2hub name->ID maps.

Inputs (all local):
  shugo_recipes.json   parsed shugo.gg crafting page (690 li records)
  a2h_cache.json       per-page {name, kr, comps:[[id,name,qty]]} from fetch_a2h.py
  data_craft_gl.json.bak  old GL data (craft_n/craft_r/craft_cat/craft_g/cn_fix/name_fix)
  %TEMP%\\glmeta.json     GL meta (id -> [id, cn, cat, subcat, grade, worldids])
  _archive\\data\\item_names_full.json  id -> cn name (for cn_fix fallback)
Output:
  data_craft_gl.json (new), rebuild_log.json
"""
import html
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.dirname(HERE)
WS = os.path.dirname(os.path.dirname(SERVER))
SHUGO = os.path.join(HERE, "shugo_recipes.json")
CACHE = os.path.join(HERE, "a2h_cache.json")
BAK = os.path.join(SERVER, "data_craft_gl.json.bak")
META = os.path.expandvars(os.path.join(r"%TEMP%", "glmeta.json"))
NAMES_FULL = os.path.join(WS, "_archive", "data", "item_names_full.json")
OUT = os.path.join(SERVER, "data_craft_gl.json")
LOG = os.path.join(HERE, "rebuild_log.json")


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def load(p):
    return json.load(io.open(p, encoding="utf-8"))


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    recs = load(SHUGO)
    cache = load(CACHE)
    bak = load(BAK)
    meta = load(META)
    names_full = load(NAMES_FULL)

    bak_n = bak.get("craft_n", {})
    bak_r = bak.get("craft_r", {})
    bak_cat = bak.get("craft_cat", {})
    bak_g = bak.get("craft_g", {})
    bak_cn = bak.get("cn_fix", {})
    bak_nf = bak.get("name_fix", {})

    meta_items = {str(it[0]): it for it in meta.get("items", [])}
    meta_ids = set(meta_items)
    meta_cat = {k: it[2] for k, it in meta_items.items() if len(it) > 2 and it[2]}
    meta_grade = {k: it[4] for k, it in meta_items.items() if len(it) > 4 and it[4]}

    # ---- material name -> id dict (prefer non-kr pages, glmeta ids, bak material ids)
    bak_mat_ids = set()
    for v in bak_r.values():
        for mid, _q in v.get("i", []):
            bak_mat_ids.add(str(mid))
    # two pools: GL pages first, KR pages as fallback
    name2ids = {"gl": {}, "kr": {}}
    for rid, rec in cache.items():
        pool = name2ids["kr"] if rec.get("kr") else name2ids["gl"]
        if rec.get("name"):
            pool.setdefault(norm(html.unescape(rec["name"])), set()).add(rid)
        for mid, nm, _q in rec.get("comps", []):
            if nm:
                pool.setdefault(norm(html.unescape(nm)), set()).add(str(mid))
    for rid, nm in bak_n.items():
        name2ids["gl"].setdefault(norm(html.unescape(nm)), set()).add(str(rid))
    DBN = os.path.join(HERE, "db_names.json")
    if os.path.exists(DBN):
        for rid, nm in json.load(io.open(DBN, encoding="utf-8")).items():
            name2ids["gl"].setdefault(norm(html.unescape(nm)), set()).add(str(rid))

    def resolve_mat(nm):
        k = norm(nm)
        ids = name2ids["gl"].get(k) or name2ids["kr"].get(k)
        if not ids:
            return None, []
        gl = [i for i in ids if i in meta_ids]
        pool = gl or sorted(ids)
        pref = [i for i in pool if i in bak_mat_ids]
        pick = sorted(pref or pool)[0]
        return pick, sorted(ids - {pick})

    # ---- dedupe shugo batch variants: group by name, sig = per-unit mats
    by_name = {}
    for r in recs:
        by_name.setdefault(r["name"], []).append(r)

    def vsig(r):
        q = r["q"] or 1
        return tuple(sorted((norm(n), round(qt / q, 4)) for n, qt in r["mats"]))

    variants = {}  # name -> list of representative records (min q per distinct sig)
    for nm, lst in by_name.items():
        seen = {}
        for r in lst:
            s = vsig(r)
            cur = seen.get(s)
            if cur is None or (r["q"] or 1) < (cur["q"] or 1):
                seen[s] = r
        variants[nm] = sorted(seen.values(), key=lambda r: r["q"] or 1)

    # ---- candidate ids per name
    bak_norm2ids = {}
    for rid, nm in bak_n.items():
        bak_norm2ids.setdefault(norm(html.unescape(nm)), set()).add(str(rid))
    cache_norm2ids = {}
    for rid, rec in cache.items():
        if rec.get("name"):
            cache_norm2ids.setdefault(norm(html.unescape(rec["name"])), set()).add(rid)
    if os.path.exists(DBN):
        for rid, nm in json.load(io.open(DBN, encoding="utf-8")).items():
            cache_norm2ids.setdefault(norm(html.unescape(nm)), set()).add(str(rid))

    def bak_sig(rid):
        v = bak_r.get(rid)
        if not v:
            return None
        q = v.get("q") or 1
        return tuple(sorted((str(mid), round(qt / q, 4)) for mid, qt in v.get("i", [])))

    DISC_CAT = {"Blacksmithing": "武器", "Armorsmithing": "防具",
                "Handicrafting": "飾品", "Alchemy": "消耗品", "Cooking": "消耗品"}
    PREFIX_CAT = {"1": "武器", "2": "防具", "3": "飾品", "5": "消耗品"}

    craft_r, craft_n, craft_cat, craft_g, cn_fix, name_fix = {}, {}, {}, {}, {}, {}
    flags = {"no_mat_id": [], "unassigned": [], "positional": [], "single_forced": []}
    stats = {"names": 0, "variants": 0, "out_ids": 0, "multi_assign": 0}

    for nm, vlist in sorted(variants.items()):
        stats["names"] += 1
        cands = sorted(bak_norm2ids.get(norm(nm), set()) | cache_norm2ids.get(norm(nm), set()))
        if not cands:
            flags["unassigned"].append({"name": nm, "why": "no candidate ids"})
            continue
        # convert variant mats to ids
        vitems = []
        ok = True
        for v in vlist:
            mats = []
            for mn, qt in v["mats"]:
                mid, _alt = resolve_mat(mn)
                if mid is None:
                    flags["no_mat_id"].append({"name": nm, "mat": mn})
                    ok = False
                    break
                mats.append([mid, qt])
            if not ok:
                continue
            vitems.append((v, mats))
        if not vitems:
            continue
        # match variants to candidate ids via backup material signatures
        assigned = {}  # rid -> (v, mats)
        leftover_v = []
        for v, mats in vitems:
            vs = tuple(sorted((mid, round(qt / (v["q"] or 1), 4)) for mid, qt in mats))
            m = [rid for rid in cands if bak_sig(rid) == vs]
            if m:
                for rid in m:
                    assigned[rid] = (v, mats)
                stats["multi_assign"] += len(m) - 1
            else:
                leftover_v.append((v, mats))
        # leftover variants: forced single / positional
        if leftover_v:
            un = [rid for rid in cands if rid not in assigned]
            if len(cands) == 1 and len(leftover_v) == 1:
                assigned[cands[0]] = leftover_v[0]
                flags["single_forced"].append(nm)
            elif len(un) == len(leftover_v):
                for (v, mats), rid in zip(leftover_v, sorted(un)):
                    assigned[rid] = (v, mats)
                flags["positional"].append(nm)
            else:
                for v, mats in leftover_v:
                    flags["unassigned"].append({"name": nm, "why": "variant unmatched",
                                                "cands": cands, "mats": mats, "q": v["q"]})
        for rid, (v, mats) in sorted(assigned.items()):
            stats["out_ids"] += 1
            stats["variants"] += 1
            src = bak_r.get(rid, {})
            craft_r[rid] = {
                "i": mats,
                "q": v["q"] or 1,
                "cp": src.get("cp", 0),
                "c": src.get("c", 0),
                "gold": src.get("gold", 0),
            }
            craft_n[rid] = nm
            if rid in bak_cat and bak_cat[rid]:
                craft_cat[rid] = bak_cat[rid]
            elif rid in meta_cat:
                craft_cat[rid] = meta_cat[rid]
            elif v.get("disc") in DISC_CAT:
                craft_cat[rid] = DISC_CAT[v["disc"]]
            else:
                craft_cat[rid] = PREFIX_CAT.get(rid[0], "")
            if rid in bak_g and bak_g[rid]:
                craft_g[rid] = bak_g[rid]
            elif rid in meta_grade:
                craft_g[rid] = meta_grade[rid]
            if rid not in cn_fix and rid in bak_cn:
                cn_fix[rid] = bak_cn[rid]
            if rid not in cn_fix and rid in names_full:
                cn_fix[rid] = names_full[rid]
            if rid in bak_nf:
                name_fix[rid] = bak_nf[rid]

    # cn_fix fallback for material ids too
    for v in craft_r.values():
        for mid, _q in v["i"]:
            if str(mid) not in cn_fix and str(mid) in names_full:
                cn_fix[str(mid)] = names_full[str(mid)]

    out = {"craft_r": craft_r, "craft_n": craft_n, "craft_cat": craft_cat,
           "craft_qr": {}, "craft_g": craft_g, "cn_fix": cn_fix, "name_fix": name_fix}
    with io.open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))

    cat_dist = {}
    for v in craft_cat.values():
        cat_dist[v or "(empty)"] = cat_dist.get(v or "(empty)", 0) + 1
    log = {"stats": stats, "flags": flags, "cat_dist": cat_dist,
           "size": os.path.getsize(OUT),
           "spot": {nm: {rid: craft_r[rid] for rid in sorted(craft_r) if craft_n.get(rid) == nm}
                    for nm in ["Magic Crystal", "True Dragon Lord Bow",
                               "Novice Alchemist's Scale (Bound)", "Spiritstone Powder",
                               "Life Serum (Bound)"]}}
    with io.open(LOG, "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=1)
    print(json.dumps(log, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()