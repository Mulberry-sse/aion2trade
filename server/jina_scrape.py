#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
jina_scrape.py - Aion2 (永恆之塔2) 基纳多平台比价爬虫
平台: DD373 (SSR) / 7881 (签名API) / UU898 (ashx API) / lulu233 (Nuxt API)
输出: JSON {updated, platforms:{...stats}, items:[...]}
用法: python3 jina_scrape.py [--out PATH] [--quick] [--platform dd373,7881,...]
仅用标准库。
"""
import re, json, time, hashlib, math, sys, os, random
import urllib.request, urllib.error, http.cookiejar

DEFAULT_OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jina_data.json")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")
DELAY = 0.30  # 请求间隔秒

def md5hex(s):
    return hashlib.md5(s.encode("utf-8")).hexdigest()

def _decode_body(fh):
    raw = fh.read()
    enc = (fh.headers.get("Content-Encoding") or "").lower()
    if "gzip" in enc:
        import gzip
        raw = gzip.decompress(raw)
    elif "deflate" in enc:
        import zlib
        try:
            raw = zlib.decompress(raw)
        except zlib.error:
            raw = zlib.decompress(raw, -zlib.MAX_WBITS)
    charset = fh.headers.get_content_charset() or "utf-8"
    return raw.decode(charset, "replace")

def http_req(url, opener=None, headers=None, data=None, timeout=25, retries=2):
    """简单 HTTP GET/POST, 返回文本; data 非空则 POST bytes. 自动解 gzip/deflate."""
    hdrs = {"User-Agent": UA, "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate"}
    if headers:
        hdrs.update(headers)
    hdrs = {k: v for k, v in hdrs.items() if v is not None}  # None 值会令 http.client 抛异常
    body = data.encode("utf-8") if isinstance(data, str) else data
    last_err = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=hdrs)
            fh = opener.open(req, timeout=timeout) if opener else urllib.request.urlopen(req, timeout=timeout)
            return _decode_body(fh)
        except Exception as e:  # noqa
            last_err = e
            time.sleep(1.5 * (attempt + 1))
    print("  [warn] request failed %s : %s" % (url, last_err))
    return None

def norm_amount(num_str, unit):
    """万/亿 -> 万基纳"""
    v = float(num_str)
    if unit == "亿":
        v *= 10000
    return v

# ---------------------------------------------------------------- DD373
# 分頁模板: 位置6=頁碼 (来自页面内嵌 jsDataJson.pageGt1Href, "####"=页码)
DD_LIST = "https://www.dd373.com/s-r0f5te-0-0-0-0-0-pccpee-0-0-0-0-0-{p}-0-0-0.html"
DD_DETAIL_WARM = "https://www.dd373.com/detail-DB20261216234141-16948.html"
DD_HOME = "https://www.dd373.com/"
# WAF 實測規則 (2026-12-17): /s- 路徑 path+query 長度 >=21 字元必觸發阿里雲滑塊驗證;
# 詳情頁/首頁/sitemap 豁免。下面的短基底 URL 僅 14 字元 -> 不會被擋, 但只有第一頁 20 條。
DD_BASE = "https://www.dd373.com/s-r0f5te.html"
# 2026-12-23 實測: 已知蜘蛛 UA (Baiduspider/Googlebot/Bytespider) 豁免滑塊驗證, 長分頁 URL
# 純 HTTP 直接放行 (robots.txt 對蜘蛛 Allow: /)。滑塊 verify 現回 F001 (連真人瀏覽器環境都拒),
# 改用蜘蛛 UA 抓全分頁, playwright 滑塊路徑移除。
DD_UA = ("Mozilla/5.0 (compatible; Baiduspider/2.0; "
         "+http://www.baidu.com/search/spider.html)")
DD_WIN_PAGES = 18  # 每輪掃描頁數 (18 頁 x ~0.7s ≈ 13s, 控制單輪時長)
DD_NWIN = 15       # 窗口數: 15 x 18 >= 256 頁全覆蓋, 游標輪播

def norm_race(race):
    """统一种族名写法: 全角括号, 去空格"""
    if not race:
        return ""
    r = race.replace("(", "（").replace(")", "）")
    return re.sub(r"\s+", "", r)

# ---------------------------------------------------------------- 基納分類 (供 K線分維: 地區/種族/服務器)
# 簡繁小補丁: race 用簡體 (台服/韩服/跨服专区), 伺服器名極少簡繁混用 (僅 DD373 零星)
_S2T_MIN = {"台": "臺", "韩": "韓", "亚": "亞", "欧": "歐", "东": "東", "专": "專", "区": "區",
            "尔": "爾", "纳": "納", "凯": "凱", "内": "內", "玛": "瑪", "库": "庫", "龙": "龍",
            "时": "時", "车": "車", "术": "術", "药": "藥", "营": "營", "战": "戰", "无": "無"}

def _tw_min(s):
    return "".join(_S2T_MIN.get(c, c) for c in (s or ""))

# 主市場正名表 (種族+編號 -> 中文名), 正典 1-18
SRV_NUM2NAME = {
    "魔1": "伊斯拉佩爾", "魔2": "吉凱爾", "魔3": "崔妮爾", "魔4": "露梅爾", "魔5": "瑪爾庫坦",
    "魔6": "阿斯佩爾", "魔7": "艾萊修奇卡", "魔8": "布里特拉", "魔9": "奈蒙", "魔10": "哈達爾",
    "魔11": "盧德萊", "魔12": "鄔爾古倫", "魔13": "默尼", "魔14": "奧達爾", "魔15": "簡卡卡",
    "魔16": "克羅梅德", "魔17": "奎靈", "魔18": "巴巴隆",
    "天1": "希埃爾", "天2": "奈薩肯", "天3": "白傑爾", "天4": "凱西內爾", "天5": "尤斯迪埃",
    "天6": "艾瑞爾", "天7": "普雷奇翁", "天8": "梅斯蘭泰達", "天9": "希塔尼耶", "天10": "納尼亞",
    "天11": "塔哈巴達", "天12": "路特斯", "天13": "韮爾諾斯", "天14": "達彌努", "天15": "卡薩卡",
    "天16": "巴卡爾摩", "天17": "天加隆", "天18": "科奇隆",
}
# 超出正名表 (編號>18, 由資料觀察; 英/中/韓名併用同一鍵). 無中文名者 (魔22/魔23/天23) 不列, 退回英文名.
SRV_NUM2NAME_EXT = {
    "魔19": "法夫尼爾", "魔20": "因得納赫", "魔21": "伊斯夏爾肯",
    "天19": "伊修特勒", "天20": "提亞馬特", "天21": "波伊塔",
}
SRV_NUM2NAME_ALL = dict(SRV_NUM2NAME); SRV_NUM2NAME_ALL.update(SRV_NUM2NAME_EXT)
# 名稱->編號 反查 (供 lulu233 只給主名時 bridging), 含 EXT 與音譯變體
SRV_NAME2NUM = {v: k for k, v in SRV_NUM2NAME_ALL.items()}
SRV_NAME2NUM["菲爾諾斯"] = "天13"  # 韮/菲 音譯變體 (7881「菲爾諾斯 天13」印證同服)
_HANGUL = re.compile(r"[\u1100-\u11FF\u3130-\u318F\uAC00-\uD7AF]")

def _srv_base(s):
    """伺服器名 -> 主名: 去韓文前綴, 取第一個詞, 簡繁歸一"""
    s = _HANGUL.sub("", (s or "").strip())
    toks = s.split()
    return _tw_min(toks[0]) if toks else ""

def srv_canon(srv):
    """伺服器 -> 正規鍵 (顯示名). 優先用 種族+編號 (跨語言穩定, 英/中/韓名皆含編號),
    無編號時用名稱對照表 (lulu233 只給主名). 回傳空字串代表無法分類 (如 UU898)."""
    s = (srv or "").strip()
    if not s:
        return ""
    m = re.search(r"(魔|天)\s*(\d+)", s)
    if m:
        num = m.group(1) + m.group(2)
        name = SRV_NUM2NAME_ALL.get(num)
        if name:
            return name
        return _srv_base(s) or num  # 編號超出已知表: 用資料中的名稱或編號
    base = _srv_base(s)
    num = SRV_NAME2NUM.get(base)
    if num:
        return SRV_NUM2NAME_ALL.get(num) or base
    return base or ""

def race_parts(race):
    """race -> (種族, 地區). 例: 天族（臺服）-> ("天族","臺服"); 簡繁歸一. 空 race 回 ("","")."""
    r = _tw_min(race or "")
    m = re.match(r"^(.*?)（(.*?)）$", r)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return r.strip(), ""

def parse_dd373_page(html):
    items = []
    # 按卡片切块
    blocks = html.split('<div class="goods-list-item">')[1:]
    for b in blocks:
        m_url = re.search(r'href="(/detail-[^"]+\.html)"', b)
        m_ti = re.search(r'([\d.]+)\s*(万|亿)基纳\s*=\s*([\d.]+)\s*元', b)
        if not (m_url and m_ti):
            continue
        m_rs = re.search(r'game-qufu-value\s*">\s*<a[^>]*>([^<]+)</a>\s*/\s*<a[^>]*>([^<]+)</a>', b)
        race = norm_race(m_rs.group(1).strip()) if m_rs else ""
        server = m_rs.group(2).strip() if m_rs else ""
        amount = norm_amount(m_ti.group(1), m_ti.group(2))
        price = float(m_ti.group(3))
        if price <= 0 or amount <= 0:
            continue
        items.append({
            "platform": "DD373",
            "race": race, "server": server,
            "amount": amount, "price": price,
            "ratio": round(amount / price, 3),
            "url": "https://www.dd373.com" + m_url.group(1),
            "title": ("%g万基纳=%g元" % (amount, price)),
        })
    return items

def scrape_dd373(max_pages=None, win=0, log=print):
    """蜘蛛 UA 純 HTTP 全分頁抓取 + 頁輪播 (2026-12-23: 蜘蛛 UA 豁免 WAF 滑塊)。
    max_pages: 只抓前 N 頁 (quick 模式); win: 頁輪播窗口, 每輪 DD_WIN_PAGES 頁。"""
    if max_pages:
        start, end = 1, max_pages
    else:
        start = 1 + DD_WIN_PAGES * win
        end = start + DD_WIN_PAGES
    items, seen = [], set()
    total_recs = -1
    fails = 0
    for pg in range(start, end + 1):
        if pg > start:
            time.sleep(DELAY)
        html = http_req(DD_LIST.format(p=pg), headers={"User-Agent": DD_UA})
        if html is None or "goods-list-item" not in html:
            fails += 1
            log("  [dd373] page %d blocked/empty (fails=%d)" % (pg, fails))
            if fails >= 3:
                log("  [dd373] 3 consecutive blocks, stop at page %d" % pg)
                break
            continue
        fails = 0
        if total_recs < 0:
            m_cnt = re.search(r'找到<span[^>]*>(\d+)</span>条记录', html)
            total_recs = int(m_cnt.group(1)) if m_cnt else -1
        for it in parse_dd373_page(html):
            if it["url"] not in seen:
                seen.add(it["url"])
                items.append(it)
    log("  [dd373] pages %d..%d -> %d items (records=%s)" % (start, end, len(items), total_recs))
    return items, total_recs

# ---------------------------------------------------------------- 7881
P7881_URL = "https://gw.7881.com/goods-service-api/api/goods/list"
P7881_PREFIX = "lb88ebb30d3ecb40d2bd6c7393a835c2c5"

def post_7881(body_obj, sort_type=None):
    body = json.dumps(body_obj, separators=(",", ":"), ensure_ascii=False)
    ts = str(int(time.time() * 1000))
    inner = md5hex(P7881_PREFIX + ts)
    sign = md5hex(inner + body)
    headers = {
        "Content-Type": "application/json",
        "Origin": "https://search.7881.com",
        "Referer": "https://search.7881.com/",
        "lb-timestamp": ts,
        "lb-sign": sign,
    }
    # 风控返回验证码 HTML 页时退避重试 (2次即放弃: 刷新加快后失败页太多会拖垮单轮耗时)
    for _ in range(2):
        txt = http_req(P7881_URL, headers=headers, data=body)
        if txt is None:
            time.sleep(1.5)
            continue
        if txt.lstrip()[:1] == "<":  # HTML (captcha/错误页) -> 退避重试
            time.sleep(1.5)
            continue
        try:
            return json.loads(txt)
        except Exception:  # noqa
            return None
    return None

def scrape_7881(pages_default=20, pages_cheap=5, win=0, log=print):
    items, seen = [], set()
    records = -1
    def fetch_pages(sort_type, n, start):
        nonlocal records
        got = 0
        for p in range(start, start + n):
            body = {"gameId": "G6212", "gtid": 100001, "pageNum": p, "pageSize": 30}
            if sort_type:
                body["goodsSortType"] = sort_type
            j = post_7881(body)
            if not j or j.get("code") != 0:
                log("  [7881] page %d err: %s" % (p, (j or {}).get("msg")))
                time.sleep(1.0)
                continue
            b = j.get("body") or {}
            if records < 0:
                records = int(b.get("records") or -1)
                log("  [7881] records=%s" % records)
            for it in (b.get("results") or []):
                gid = str(it.get("goodsId"))
                if gid in seen:
                    continue
                seen.add(gid)
                try:
                    amount = float(it.get("pernum") or 0)
                    price = float(it.get("price") or 0)
                except (TypeError, ValueError):
                    continue
                if amount <= 0 or price <= 0:
                    continue
                items.append({
                    "platform": "7881",
                    "race": norm_race((it.get("groupName") or "").strip()),
                    "server": (it.get("serverName") or "").strip(),
                    "amount": amount, "price": price,
                    "ratio": round(amount / price, 3),
                    "url": "https://search.7881.com/%s.html" % gid,
                    "title": (it.get("title") or "")[:60],
                })
                got += 1
            time.sleep(DELAY)
        return got
    fetch_pages(None, pages_default, 1 + 20 * win)
    fetch_pages("3", pages_cheap, 1 + 5 * win)
    log("  [7881] parsed %d items" % len(items))
    return items, records

# ---------------------------------------------------------------- UU898
UU_API = "https://www.uu898.com/inc/GetCommodities.ashx?gm=1726&c=1401&p={p}"
UU_REF = "https://www.uu898.com/newTrade-1726-c1401/"

def scrape_uu898(max_pages=30, log=print):
    items = []
    for p in range(1, max_pages + 1):
        txt = http_req(UU_API.format(p=p), headers={"Referer": UU_REF})
        if txt is None:
            break
        txt = txt.strip()
        if not txt or txt.startswith("[[]"):
            break  # 空
        try:
            j = json.loads(txt)
        except Exception:  # noqa
            break
        rows = j[0] if isinstance(j, list) and j else []
        if not rows:
            break
        for row in rows:
            frag = row.get("Value") or ""
            # 标题: 去标签后找 X万基纳
            text = re.sub(r"<[^>]+>", " ", frag)
            m_ti = re.search(r'([\d.]+)\s*(万|亿)基纳', text)
            m_q = re.search(r'data-q="([\d.]+)\|', frag)
            if not (m_ti and m_q):
                continue
            amount = norm_amount(m_ti.group(1), m_ti.group(2))
            price = float(m_q.group(1))
            if price <= 0 or amount <= 0:
                continue
            m_key = re.search(r'href="(/newidtra[^"]*|/newIDTrade[^"]*)"', frag)
            url = ("https://www.uu898.com" + m_key.group(1)) if m_key else UU_REF
            items.append({
                "platform": "UU898",
                "race": "", "server": "",
                "amount": amount, "price": price,
                "ratio": round(amount / price, 3),
                "url": url,
                "title": ("%g万基纳=%g元" % (amount, price)),
            })
        time.sleep(DELAY)
        if len(rows) < 12:
            break
    log("  [uu898] parsed %d items" % len(items))
    return items, len(items)

# ---------------------------------------------------------------- lulu233
LL_URL = "https://lulu233.com/api/goods/goods/queryByPage"
LL_GAME = "1983455802783035396"
LL_CAT = "1998679620088557569"

def scrape_lulu233(max_pages=None, log=print):
    items, seen = [], set()
    total = -1
    pages = 1
    p = 1
    while p <= (max_pages or pages or 1):
        body = json.dumps({
            "goods": {"bizType": 2, "gameId": LL_GAME, "categoryTreePath": LL_CAT},
            "attrs": [],
            "page": {"pageNum": p, "pageSize": 100, "orderByColumn": "", "asc": ""},
        }, separators=(",", ":"))
        txt = http_req(LL_URL, headers={
            "Content-Type": "application/json",
            "Origin": "https://www.lulu233.com",
            "Referer": "https://www.lulu233.com/buy/%s?bizType=2" % LL_GAME,
        }, data=body)
        if txt is None:
            time.sleep(1.0)
            continue
        try:
            j = json.loads(txt)
        except Exception:  # noqa
            break
        if str(j.get("code")) != "200":
            log("  [lulu233] err: %s" % j.get("msg"))
            break
        d = j.get("data") or {}
        if total < 0:
            total = int(d.get("total") or 0)
            pages = int(d.get("pages") or 1)
            log("  [lulu233] total=%s pages=%s" % (total, pages))
            if max_pages:
                pages = min(pages, max_pages)
        for rec in (d.get("records") or []):
            g = rec.get("goods") or {}
            try:
                amount = float(g.get("numOfUnit") or 0)
                price = float(g.get("goodsPrice") or 0)
            except (TypeError, ValueError):
                continue
            if amount <= 0 or price <= 0:
                continue
            gid = str(g.get("id"))
            if gid in seen:
                continue
            seen.add(gid)
            region = (g.get("regionNames") or "").strip()
            race, server = "", region
            if "/" in region:
                race, server = region.split("/", 1)
            items.append({
                "platform": "lulu233",
                "race": norm_race(race.strip()), "server": server.strip(),
                "amount": amount, "price": price,
                "ratio": round(amount / price, 3),
                "url": "https://www.lulu233.com/product/%s/1" % gid,
                "title": (g.get("goodsName") or "")[:60],
            })
        p += 1
        if p > pages:
            break
        time.sleep(DELAY)
    log("  [lulu233] parsed %d items" % len(items))
    return items, total

# ---------------------------------------------------------------- main
PLATFORMS = {
    "dd373": ("DD373", scrape_dd373),
    "7881": ("7881", scrape_7881),
    "uu898": ("UU898", scrape_uu898),
    "lulu233": ("lulu233", scrape_lulu233),
}

def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # Windows gbk 主控台防中文亂碼
    except Exception:  # noqa
        pass
    args = sys.argv[1:]
    out = DEFAULT_OUT
    quick = "--quick" in args
    only = None
    for i, a in enumerate(args):
        if a == "--out" and i + 1 < len(args):
            out = args[i + 1]
        if a == "--platform" and i + 1 < len(args):
            only = [x.strip() for x in args[i + 1].split(",")]
    if quick:
        kw = {"max_pages": 3}
    else:
        kw = {}

    all_items = []
    plat_stats = {}
    t0 = time.time()
    now_str = time.strftime("%Y-%m-%d %H:%M:%S")
    # 旧数据 (用于按平台保留: 某平台这轮失败/被风控时沿用上次成功的数据)
    old_data = None
    try:
        with open(out, encoding="utf-8") as f:
            old_data = json.load(f)
    except Exception:  # noqa
        old_data = None
    old_items_by_plat = {}
    if old_data:
        for it in old_data.get("items") or []:
            old_items_by_plat.setdefault(it.get("platform"), []).append(it)

    # 頁輪播指針: 7881 = 3 個窗口 (20 默认排序頁 + 5 cheap排序頁); DD373 = 15 個窗口 x 18 頁
    state_path = os.path.join(os.path.dirname(os.path.abspath(out)), "jina_state.json")
    try:
        _st = json.load(open(state_path, encoding="utf-8"))
    except Exception:  # noqa
        _st = {}
    win = int(_st.get("win") or 0) % 3
    win_dd = int(_st.get("winDD") or 0) % DD_NWIN
    try:
        with open(state_path, "w", encoding="utf-8") as f:
            json.dump({"win": (win + 1) % 3, "winDD": (win_dd + 1) % DD_NWIN}, f)
    except Exception:  # noqa
        pass

    def carry_over(name):
        """沿用旧数据中该平台的条目与统计, 标记 stale"""
        its = [dict(x, ts=int(time.time())) for x in old_items_by_plat.get(name) or []]
        st = dict(((old_data or {}).get("platforms") or {}).get(name) or {})
        st["count"] = len(its)
        st["stale"] = True
        st.setdefault("updated", (old_data or {}).get("updated") or now_str)
        if its:
            all_items.extend(its)
        plat_stats[name] = st
        print("  [%s] carry over %d items from previous run (stale)" % (name, len(its)))

    for key, (name, fn) in PLATFORMS.items():
        if only and key not in only:
            carry_over(name)  # 本轮不抓的平台直接沿用旧数据
            continue
        print("[%s] scraping..." % name)
        try:
            if quick:
                if fn is scrape_dd373:
                    items, recs = fn(max_pages=3)
                elif fn is scrape_7881:
                    items, recs = fn(pages_default=3, pages_cheap=2)
                elif fn is scrape_uu898:
                    items, recs = fn(max_pages=2)
                else:
                    items, recs = fn(max_pages=2)
            else:
                if fn is scrape_7881:
                    items, recs = fn(win=win)  # 頁輪播: 每輪只掃 1/3 頁, 3 輪覆蓋全部
                elif fn is scrape_dd373:
                    items, recs = fn(win=win_dd)  # 頁輪播: 每輪只掃 1/15 頁, 15 輪覆蓋全部
                else:
                    items, recs = fn()
            for it in items:
                it["ts"] = int(time.time())
            if not items and old_items_by_plat.get(name):
                carry_over(name)  # 抓到 0 条但有旧数据 -> 沿用 (UU898 一直为空则无旧数据可沿用)
                continue
            if name in ("7881", "DD373"):
                # 頁輪播合併: 本輪未掃到但 30 分鐘內掃過的舊条目保留, 保證全部頁的覆盖都上看板
                # (DD373 一整輪輪播 ~17 分鐘, TTL 需大於輪播週期否則長尾區服永遠缺數據)
                now_ts = int(time.time())
                new_urls = {it.get("url") for it in items}
                kept = 0
                for old_it in old_items_by_plat.get(name) or []:
                    if old_it.get("url") in new_urls:
                        continue
                    if now_ts - int(old_it.get("ts") or 0) < 1800:
                        items.append(old_it)
                        kept += 1
                if kept:
                    print("  [%s] merged %d carried items (within 30min)" % (name, kept))
            all_items.extend(items)
            ratios = [it["ratio"] for it in items]
            prices = [it["price"] for it in items]
            plat_stats[name] = {
                "count": len(items),
                "records": recs,
                "max_ratio": round(max(ratios), 3) if ratios else 0,
                "avg_ratio": round(sum(ratios) / len(ratios), 3) if ratios else 0,
                "min_price": round(min(prices), 2) if prices else 0,
                "max_price": round(max(prices), 2) if prices else 0,
                "updated": now_str,
                "stale": False,
            }
        except Exception as e:  # noqa
            import traceback
            traceback.print_exc()
            if old_items_by_plat.get(name):
                carry_over(name)
            else:
                plat_stats[name] = {"count": 0, "error": str(e)}
    # 合理性过滤
    all_items = [it for it in all_items
                 if 0 < it["price"] < 200000 and 0 < it["amount"] < 5e7 and it["ratio"] < 20000]
    all_items.sort(key=lambda x: -x["ratio"])
    data = {
        "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_sec": round(time.time() - t0, 1),
        "platforms": plat_stats,
        "total": len(all_items),
        "items": all_items,
    }
    # 安全保护: 新数据远少于旧数据 (疑似风控拦截) 时保留旧文件
    try:
        with open(out, encoding="utf-8") as f:
            old_total = int(json.load(f).get("total") or 0)
        if old_total and len(all_items) < old_total * 0.5:
            print("WARN: new %d items < 50%% of old %d (likely anti-bot) - keeping old file"
                  % (len(all_items), old_total))
            return
    except Exception:  # noqa
        pass
    tmp = out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, out)
    # 大盤歷史快照: 每次抓取記錄全场總匯率 (sumamount/sumprice, 萬金/元), 供首頁基納大盤計算24時漲跌
    try:
        hist_path = os.path.join(os.path.dirname(os.path.abspath(out)), "jina_hist.json")
        try:
            hist = json.load(open(hist_path, encoding="utf-8"))
            if not isinstance(hist, list):
                hist = []
        except Exception:  # noqa
            hist = []
        amt = sum(float(x.get("amount") or 0) for x in all_items)
        pri = sum(float(x.get("price") or 0) for x in all_items)
        # 分維匯率: 地區(reg)/種族(fac)/服務器(srv) + 大盤(big: 種族×地區)及各大盤內小區服(srvbig), rate = sum(amount萬)/sum(price元)
        agg = {"reg": {}, "fac": {}, "srv": {}}  # dim -> key -> [amt, pri]
        big = {}     # 大盤 (種族×地區, 繁中全名) -> [amt, pri]
        srvbig = {}  # 大盤 -> {正規伺服器名 -> [amt, pri]}
        for x in all_items:
            a = float(x.get("amount") or 0)
            p = float(x.get("price") or 0)
            if p <= 0:
                continue
            fac, reg = race_parts(x.get("race"))
            if reg:
                e = agg["reg"].setdefault(reg, [0.0, 0.0]); e[0] += a; e[1] += p
            if fac:
                e = agg["fac"].setdefault(fac, [0.0, 0.0]); e[0] += a; e[1] += p
            sc0 = srv_canon(x.get("server"))  # 未加前綴的正規伺服器名 (供 srvbig)
            sc = sc0
            if sc and fac == "跨服專區":
                sc = "跨服·" + sc  # 跨服专区按種族分 (魔族/天族區), 加前綴避免與真實伺服器混淆
            if sc:
                e = agg["srv"].setdefault(sc, [0.0, 0.0]); e[0] += a; e[1] += p
            race = _tw_min(x.get("race") or "").strip()  # 大盤鍵 = 繁中.full race (魔族（臺服）等)
            if race:
                e = big.setdefault(race, [0.0, 0.0]); e[0] += a; e[1] += p
                if sc0:
                    e2 = srvbig.setdefault(race, {}).setdefault(sc0, [0.0, 0.0]); e2[0] += a; e2[1] += p
        def _rates(d):
            return {k: round(v[0] / v[1], 2) for k, v in d.items() if v[1] > 0}
        snap = {"ts": data["updated"], "v": round(amt / pri, 2) if pri > 0 else None, "n": len(all_items),
                "reg": _rates(agg["reg"]), "fac": _rates(agg["fac"]), "srv": _rates(agg["srv"]),
                "big": _rates(big), "srvbig": {r: _rates(sd) for r, sd in srvbig.items()}}
        # 快照節流: 主看板高頻刷新(1min級), 但 K線快照仍 ~5分鐘一筆
        # (2200筆上限 ≈ 7.6天覆蓋7日K線; K線粒度最小5分鐘, 更密的快照無意義)
        skip_snap = False
        if hist:
            try:
                _last_ts = time.mktime(time.strptime(str(hist[-1].get("ts") or ""), "%Y-%m-%d %H:%M:%S"))
                skip_snap = (time.time() - _last_ts) < 300
            except Exception:  # noqa
                skip_snap = False
        if skip_snap:
            print("  [hist] <5min since last snapshot, skip append")
        else:
            hist = [h for h in hist if h.get("ts") != snap["ts"]]  # 同時間戳去重 (重跑不重複記)
            hist.append(snap)
            hist.sort(key=lambda h: h.get("ts") or "")
            hist = hist[-2200:]  # 上限2200筆 (~7.6天一筆/5分鐘, 覆蓋7日K線範圍)
            tmp2 = hist_path + ".tmp"
            with open(tmp2, "w", encoding="utf-8") as f:
                json.dump(hist, f, ensure_ascii=False)
            os.replace(tmp2, hist_path)
    except Exception as e:  # noqa
        print("WARN: jina_hist append failed: %s" % e)
    print("DONE %d items -> %s (%.1fs)" % (len(all_items), out, time.time() - t0))
    for name, st in plat_stats.items():
        print("  %s: %s" % (name, st))

if __name__ == "__main__":
    main()