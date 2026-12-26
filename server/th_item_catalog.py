# -*- coding: utf-8 -*-
"""Fetch the full official Aion2 item catalog (tw.ncsoft.com/aion2/info/item)
and save id -> category map + a browsable CSV.

Output:
  th_out/item_catalog.json   {id: {n, g, t, c1, c1id, c2, c2id}}
  th_out/item_catalog.csv    UTF-8-BOM, Excel-friendly
Run:  python th_item_catalog.py
"""
import json, csv, time, sys, os, urllib.request

BASE = "https://api-goats.plaync.com"
HDR = {"Accept-Language": "zh-TW", "User-Agent": "Mozilla/5.0 (ThDashboard)"}
WS = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(WS, "th_out")
LOG = os.path.join(OUT, "th_item_catalog.log")

def log(msg):
    line = time.strftime("%H:%M:%S ") + msg
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")

def get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=HDR)
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            if i == tries - 1:
                raise
            time.sleep(1.5 * (i + 1))

def main():
    os.makedirs(OUT, exist_ok=True)
    # 讀舊目錄 (保留已抓過的 lv/elv, 支援斷點續抓)
    old = {}
    try:
        old = json.load(open(os.path.join(OUT, "item_catalog.json"), encoding="utf-8")).get("items", {})
    except Exception:
        pass
    cats = get(f"{BASE}/aion2/v2.0/game/item/category?locale=zh-TW")
    pairs = [(c["id"], c["name"], ch["id"], ch["name"])
             for c in cats for ch in c.get("child", [])]
    log(f"categories: {len(pairs)} sub-categories")

    items = {}
    total_req = 0
    for c1id, c1zh, c2id, c2zh in pairs:
        page, last = 1, 1
        got = 0
        while page <= last and page <= 200:
            r = get(f"{BASE}/aion2/v2.0/dict/search/item"
                    f"?page={page}&size=50&locale=zh-TW"
                    f"&category1={c1id}&category2={c2id}")
            total_req += 1
            p = r.get("pagination", {})
            last = int(p.get("lastPage", 1) or 1)
            for it in r.get("contents", []):
                iid = str(it.get("id"))
                if iid not in items:
                    items[iid] = {
                        "n": it.get("name", ""),
                        "g": it.get("grade", ""),
                        "t": bool(it.get("tradable")),
                        "img": it.get("image", "") or "",
                        "c1": c1zh, "c1id": c1id,
                        "c2": c2zh, "c2id": c2id,
                    }
                    got += 1
            page += 1
            time.sleep(0.15)
        log(f"{c1zh}/{c2zh}: +{got} (total {len(items)})")

    # 分类过滤器对新大类不认 (如 2026-12 更新新增的寵物, category1=Pet 返回 0):
    # 按品质分片全量兜底, 用响应自带的 categoryName 对照分类树补齐漏抓。
    name2pair = {}
    for c in cats:
        for ch in c.get("child", []):
            name2pair.setdefault(ch["name"], (c["id"], c["name"], ch["id"], ch["name"]))
    for g in ("Common", "Rare", "Legend", "Unique", "Epic"):
        page, last = 1, 1
        got = 0
        while page <= last and page <= 200:
            r = get(f"{BASE}/aion2/v2.0/dict/search/item"
                    f"?page={page}&size=50&locale=zh-TW&grades={g}")
            total_req += 1
            p = r.get("pagination", {})
            last = int(p.get("lastPage", 1) or 1)
            for it in r.get("contents", []):
                iid = str(it.get("id"))
                cn = it.get("categoryName")
                if iid not in items and cn in name2pair:
                    c1id, c1zh, c2id, c2zh = name2pair[cn]
                    items[iid] = {
                        "n": it.get("name", ""),
                        "g": it.get("grade", ""),
                        "t": bool(it.get("tradable")),
                        "img": it.get("image", "") or "",
                        "c1": c1zh, "c1id": c1id,
                        "c2": c2zh, "c2id": c2id,
                    }
                    got += 1
            page += 1
            time.sleep(0.15)
        if got:
            log(f"grade-fallback {g}: +{got} (total {len(items)})")

    # 物品詳情 (gameconst): 物品等級 lv / 裝備等級 elv —— 已有快取則跳過
    DET = "https://tw.ncsoft.com/aion2/api/gameconst/item"
    got_lv, skip_lv, fail_lv = 0, 0, 0
    for iid, d in items.items():
        o = old.get(iid) or {}
        if o.get("lv") is not None:
            d["lv"], d["elv"] = o.get("lv"), o.get("elv")
            skip_lv += 1
            continue
        try:
            r = get(f"{DET}?id={iid}&enchantLevel=0&locale=zh-TW")
            d["lv"], d["elv"] = r.get("level"), r.get("equipLevel")
            got_lv += 1
        except Exception:
            fail_lv += 1
        time.sleep(0.1)
        if (got_lv + skip_lv) % 500 == 0:
            log(f"detail: {got_lv} fetched, {skip_lv} cached, {fail_lv} failed")
    log(f"detail done: +{got_lv} fetched, {skip_lv} from cache, {fail_lv} failed")

    with open(os.path.join(OUT, "item_catalog.json"), "w", encoding="utf-8") as f:
        json.dump({"updated": time.strftime("%Y-%m-%d %H:%M:%S"), "items": items},
                  f, ensure_ascii=False)

    # category order from the official tree
    rank = {}
    for i, (c1id, _a, c2id, _b) in enumerate(pairs):
        rank[(c1id, c2id)] = i

    rows = sorted(items.items(), key=lambda kv: (rank.get((kv[1]["c1id"], kv[1]["c2id"]), 999), int(kv[0])))
    with open(os.path.join(OUT, "item_catalog.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["大类", "子类", "物品ID", "物品名称", "品质", "物品等级", "装备等级", "可交易", "图标URL"])
        for iid, d in rows:
            w.writerow([d["c1"], d["c2"], iid, d["n"], d["g"], d.get("lv", ""), d.get("elv", ""), "是" if d["t"] else "否", d["img"]])

    log(f"DONE: {len(items)} items, {total_req} requests")

if __name__ == "__main__":
    main()