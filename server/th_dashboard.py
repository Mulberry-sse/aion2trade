# -*- coding: utf-8 -*-
"""Aion2 交易行行情儀表板 伺服器 [開源外殼版]
核心模塊 (行情索引 Index / questlog 對照 / 挂單兜底抓取) 未開源,
相關 API 會返回空數據。完整實現見商業版。
資料來源: th_out/price_history_all.csv (增量跟讀), th_out/sales_latest.csv (每次請求讀)
用法: python th_dashboard.py  -> 自動開啟 http://127.0.0.1:8787
"""
import base64, bisect, csv, datetime, gzip, hashlib, ipaddress, json, os, random, re, secrets, shutil, socket, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request, webbrowser
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

WS = os.path.dirname(os.path.abspath(__file__))
DST = os.path.join(WS, "th_out")
PORT = 8787
KEEP_DAYS = 7        # 記憶體只保留最近 N 天
MAX_POINTS = 200000  # 單次 series 最多回傳點數

REGION_NAMES = {
    1: "伊斯拉佩爾 魔1", 2: "吉凱爾 魔2", 3: "崔妮爾 魔3", 4: "露梅爾 魔4", 5: "瑪爾庫坦 魔5",
    6: "阿斯佩爾 魔6", 7: "艾萊修奇卡 魔7", 8: "布里特拉 魔8", 9: "奈蒙 魔9", 10: "哈達爾 魔10",
    11: "盧德萊 魔11", 12: "鄔爾古倫 魔12", 13: "默尼 魔13", 14: "奧達爾 魔14", 15: "簡卡卡 魔15",
    16: "克羅梅德 魔16", 17: "奎靈 魔17", 18: "巴巴隆 魔18",
}
# 天族 1-18 區服名稱表
REGION_NAMES_T = {
    1: "希埃爾 天1", 2: "奈薩肯 天2", 3: "白傑爾 天3", 4: "凱西內爾 天4", 5: "尤斯迪埃 天5",
    6: "艾瑞爾 天6", 7: "普雷奇翁 天7", 8: "梅斯蘭泰達 天8", 9: "希塔尼耶 天9", 10: "納尼亞 天10",
    11: "塔哈巴達 天11", 12: "路特斯 天12", 13: "韮爾諾斯 天13", 14: "達彌努 天14", 15: "卡薩卡 天15",
    16: "巴卡爾摩 天16", 17: "天加隆 天17", 18: "科奇隆 天18",
}
# 區服 ID 對照: 魔n = 12000+n, 天n = 11000+n, 世界市場 = 70(魔)/60(天)
# 80/90 = 「兌換所」世界市場 (計價貨幣是鑽石非基納): 80=天族世界, 90=魔族世界
# 兌換所「本地」= 每區服獨立市場: 天n = 1000+n, 魔n = 2000+n
SERVERS = [(12013, "默尼 魔13區"), (70, "魔族(世界)"), (60, "天族(世界)"),
           (80, "兌換所(天族世界·鑽石)"), (90, "兌換所(魔族世界·鑽石)")]
for _i in range(1, 19):
    if _i != 13:
        SERVERS.append((12000 + _i, REGION_NAMES[_i] + "區"))
for _i in range(1, 19):
    SERVERS.append((11000 + _i, REGION_NAMES_T[_i] + "區"))
for _i in range(1, 19):
    SERVERS.append((2000 + _i, REGION_NAMES[_i] + "·兌換所"))
for _i in range(1, 19):
    SERVERS.append((1000 + _i, REGION_NAMES_T[_i] + "·兌換所"))

# 已接入采集的區服: (种族, 編號) -> game_server_id (全部 36 區已接入)
REGION_SERVER_ID = {("M", i): 12000 + i for i in range(1, 19)}
REGION_SERVER_ID.update({("T", i): 11000 + i for i in range(1, 19)})
# 兌換所「本地」區服ID: 天n = 1000+n, 魔n = 2000+n
REGION_SERVER_ID_EX = {("M", i): 2000 + i for i in range(1, 19)}
REGION_SERVER_ID_EX.update({("T", i): 1000 + i for i in range(1, 19)})

# ---- questlog.gg 交易行對照 [核心未開源] ----
# 映射規則: 天n->as 1500+n / 魔n->as 2500+n (as 僅 1-10 區, 其餘回退 eu);
# 世界市場 天->65 魔->75。完整映射與回退邏輯見商業版。
def ql_server_id(sid):
    """遊戲區服ID -> questlog.gg 區服ID (含 as/eu 回退規則)"""
    return int(sid)

def ql_listings(sid):
    """拉取 questlog.gg 上該區服的完整掛單列表 (外網代理+緩存)"""
    return []

# 外殼版fallback定義 (合成完整版時會被上方核心塊的實現替換)
_QL_CACHE = {}
_QL_LOCK = threading.Lock()
QL_TTL = 300

def log(msg):
    print(time.strftime("[%H:%M:%S] ") + msg, flush=True)

def load_names():
    names = {}
    for fn in ("item_names_full.json", "key_names_override.json"):
        try:
            names.update(json.load(open(os.path.join(WS, fn), encoding="utf-8-sig")))
        except Exception:
            pass
    return names

NAMES = load_names()
WATCH_PATH = os.path.join(DST, "watchlist.json")
def load_watch():
    try:
        return [str(k) for k in json.load(open(WATCH_PATH, encoding="utf-8-sig"))]
    except Exception:
        try:   # 首次: 沿用舊的監控清單
            return list(json.load(open(os.path.join(WS, "key_names_override.json"), encoding="utf-8-sig")).keys())
        except Exception:
            return []
WATCH = load_watch()
_watch_lock = threading.Lock()

# ── 用戶賬號 (users.json: 賬號+token, PBKDF2 哈希密碼) ──
USERS_PATH = os.path.join(DST, "users.json")
_users_lock = threading.Lock()
def _load_users():
    try:
        d = json.load(open(USERS_PATH, encoding="utf-8-sig"))
        if isinstance(d, dict) and isinstance(d.get("users"), dict):
            d.setdefault("tokens", {})
            return d
    except Exception:
        pass
    return {"users": {}, "tokens": {}}
USERDB = _load_users()
def _save_users():
    try:
        json.dump(USERDB, open(USERS_PATH, "w", encoding="utf-8"))
    except Exception:
        pass
def _pw_hash(pw, salt_hex):
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt_hex), 100000).hex()
def _valid_name(u):
    return bool(re.fullmatch(r"[A-Za-z0-9_\u4e00-\u9fff]{2,20}", u or ""))
AVATAR_DIR = os.path.join(DST, "avatars")
def _save_avatar(u, data):
    """data: data:image/(jpeg|png|webp);base64,xxx (前端已壓縮)。回傳 URL 或空字串"""
    if not data or not isinstance(data, str) or len(data) > 400000: return ""
    m = re.fullmatch(r"data:image/(jpeg|png|webp);base64,([A-Za-z0-9+/=]+)", data)
    if not m: return ""
    try:
        raw = base64.b64decode(m.group(2))
    except Exception:
        return ""
    if not raw or len(raw) > 300000: return ""
    try:
        os.makedirs(AVATAR_DIR, exist_ok=True)
        ext = "jpg" if m.group(1) == "jpeg" else m.group(1)
        fn = urllib.parse.quote(u, safe="") + "." + ext
        with open(os.path.join(AVATAR_DIR, fn), "wb") as f:
            f.write(raw)
    except Exception:
        return ""
    return "/avatar/" + fn
def auth_register(u, pw, email="", code="", nick="", avatar=""):
    """回傳 (ok, token_or_errcode); 新註冊必須郵箱驗證碼; 頭像可選"""
    u = (u or "").strip()
    if not _valid_name(u): return False, "bad_name"
    if not (isinstance(pw, str) and 6 <= len(pw) <= 64): return False, "bad_pw"
    email = (email or "").strip().lower()
    if not EMAIL_RE.fullmatch(email) or len(email) > 100: return False, "bad_email"
    nick = (nick or "").strip()[:20]
    if avatar:
        avatar = _save_avatar(u, avatar)
    with _users_lock:
        if u in USERDB["users"]: return False, "used"
    ok, err = verify_code(email, code)
    if not ok: return False, err
    with _users_lock:
        if u in USERDB["users"]: return False, "used"
        salt = secrets.token_hex(8)
        USERDB["users"][u] = {"salt": salt, "hash": _pw_hash(pw, salt), "email": email,
                              "nick": nick, "avatar": avatar, "created": time.strftime("%Y-%m-%d %H:%M:%S")}
        tok = secrets.token_hex(16)
        USERDB["tokens"][tok] = u
        _save_users()
    return True, tok
def auth_reset_pw(email, code, pw):
    """郵箱驗證碼重設密碼; 回傳 (ok, username_or_errcode)"""
    email = (email or "").strip().lower()
    if not EMAIL_RE.fullmatch(email) or len(email) > 100: return False, "bad_email"
    if not (isinstance(pw, str) and 6 <= len(pw) <= 64): return False, "bad_pw"
    ok, err = verify_code(email, code)
    if not ok: return False, err
    with _users_lock:
        usr = None
        for u, rec in USERDB["users"].items():
            if (rec.get("email") or "") == email:
                usr = u; break
        if not usr: return False, "no_user"
        salt = secrets.token_hex(8)
        USERDB["users"][usr]["salt"] = salt
        USERDB["users"][usr]["hash"] = _pw_hash(pw, salt)
        _save_users()
    return True, usr
def auth_login(u, pw):
    u = (u or "").strip()
    with _users_lock:
        rec = USERDB["users"].get(u)
        if not rec or rec["hash"] != _pw_hash(pw or "", rec["salt"]):
            return False, "bad_cred"
        tok = secrets.token_hex(16)
        USERDB["tokens"][tok] = u
        _save_users()
    return True, tok
def auth_user(token):
    with _users_lock:
        return USERDB["tokens"].get((token or "").strip()[:64])
def auth_logout(token):
    with _users_lock:
        USERDB["tokens"].pop((token or "").strip()[:64], None)
        _save_users()

# ── 幸運抽獎 (lottery.json: 獎品配置 + 抽獎周期 + 中獎名單) ──
LOTTERY_PATH = os.path.join(DST, "lottery.json")
_lot_lock = threading.Lock()
_TZ8 = 8 * 3600   # 網站統一用北京時間計算周期
LOT_CFG_DEFAULT = {"enabled": 0, "cycle": "weekly", "fixed_start": "", "fixed_end": "", "limit": 1, "prizes": []}
def _lot_load():
    try:
        d = json.load(open(LOTTERY_PATH, encoding="utf-8-sig"))
        if isinstance(d, dict) and isinstance(d.get("cfg"), dict):
            cfg = dict(LOT_CFG_DEFAULT)
            cfg.update(d["cfg"])
            if not isinstance(cfg.get("prizes"), list): cfg["prizes"] = []
            d["cfg"] = cfg
            if not isinstance(d.get("periods"), dict): d["periods"] = {}
            return d
    except Exception:
        pass
    return {"cfg": dict(LOT_CFG_DEFAULT), "periods": {}}
LOTDB = _lot_load()
def _lot_save():
    try:
        ps = LOTDB["periods"]   # 只保留最近 10 期, 防止檔案無限膨脹
        if len(ps) > 10:
            for k in sorted(ps.keys())[:-10]:
                ps.pop(k, None)
        json.dump(LOTDB, open(LOTTERY_PATH, "w", encoding="utf-8"))
    except Exception:
        pass
def _lot_parse_dt(s):
    """"YYYY-MM-DD HH:MM" (北京時間) -> epoch; 失敗回 0"""
    try:
        d = datetime.datetime.strptime(str(s).strip().replace("T", " "), "%Y-%m-%d %H:%M")
        return int(d.replace(tzinfo=datetime.timezone(datetime.timedelta(hours=8))).timestamp())
    except Exception:
        return 0
def _lot_period(now=None):
    """當前抽獎周期 -> (period_id, 下期開始ts, 錯誤碼)。cycle: daily/weekly/fixed/none"""
    now = now or time.time()
    c = LOTDB["cfg"]
    cyc = str(c.get("cycle", "weekly"))
    if cyc == "none":
        return "all", 0, ""
    if cyc == "daily":
        lt = now + _TZ8
        day0 = int(lt // 86400) * 86400 - _TZ8
        return time.strftime("%Y-%m-%d", time.gmtime(lt)), day0 + 86400, ""
    if cyc == "weekly":
        d = datetime.datetime.fromtimestamp(now + _TZ8, datetime.timezone.utc).date()
        mon = d - datetime.timedelta(days=d.weekday())
        mon_ts = int(datetime.datetime(mon.year, mon.month, mon.day, tzinfo=datetime.timezone.utc).timestamp()) - _TZ8
        iy, iw, _ = mon.isocalendar()
        return "%04d-W%02d" % (iy, iw), mon_ts + 7 * 86400, ""
    st, en = _lot_parse_dt(c.get("fixed_start", "")), _lot_parse_dt(c.get("fixed_end", ""))
    if not st or not en or st >= en:
        return "", 0, "bad_period"
    if now < st or now >= en:
        return "", en, "no_period"
    return "%d_%d" % (st, en), en, ""
def _lot_cfg_clean(prizes):
    """後台傳入的獎品列表 -> 清洗後列表 (最多 20 個)"""
    out = []
    for p in (prizes if isinstance(prizes, list) else [])[:20]:
        if not isinstance(p, dict):
            continue
        name = re.sub(r"\s+", " ", str(p.get("name", "") or "")).strip()[:24]
        if not name:
            continue
        try: w = max(0, min(1000000, int(float(p.get("weight", 0)))))
        except Exception: w = 0
        try: st = int(p.get("stock", -1))
        except Exception: st = -1
        st = -1 if st < 0 else min(1000000, st)
        note = str(p.get("note", "") or "").strip()[:40]
        out.append({"name": name, "weight": w, "stock": st, "note": note})
    return out
def _lot_draw(usr):
    """用戶 usr 抽一次 -> (ok, payload_or_errcode)。加權隨機; 庫存(-1=不限)扣減; 全空則謝謝參與"""
    with _lot_lock:
        c = LOTDB["cfg"]
        if not c.get("enabled"):
            return False, "disabled"
        pid, nxt, err = _lot_period()
        if err:
            return False, err
        per = LOTDB["periods"].setdefault(pid, {"total": 0, "used": {}, "wins": []})
        lim = max(1, min(100, int(c.get("limit", 1) or 1)))
        used = int(per.get("used", {}).get(usr, 0))
        if used >= lim:
            return False, "used"
        prizes = c.get("prizes") or []
        pool = [(i, p) for i, p in enumerate(prizes) if int(p.get("stock", -1)) != 0]
        tot_w = sum(max(0, int(p.get("weight", 0))) for _, p in pool)
        res_i, prize = -1, None
        if tot_w > 0:
            r = random.randrange(tot_w)
            acc = 0
            for i, p in pool:
                acc += max(0, int(p.get("weight", 0)))
                if r < acc:
                    res_i = i
                    break
        per["total"] = int(per.get("total", 0)) + 1
        per["used"][usr] = used + 1
        if res_i >= 0:
            p = prizes[res_i]
            if int(p.get("stock", -1)) > 0:
                p["stock"] = int(p["stock"]) - 1
            prize = {"name": str(p.get("name", ""))[:24], "note": str(p.get("note", ""))[:40]}
            wins = per.setdefault("wins", [])
            wins.append({"u": usr, "prize": prize["name"], "ts": int(time.time())})
            if len(wins) > 500:
                del wins[:-500]
        _lot_save()
        return True, {"win": 1 if prize else 0, "prize": prize, "period": pid,
                      "left": max(0, lim - used - 1), "next": nxt}
def _lot_status(usr=None):
    """前台狀態: 獎品+中獎率+周期内最新中獎+個人剩餘次數 (usr 可選)"""
    with _lot_lock:
        c = LOTDB["cfg"]
        pid, nxt, err = _lot_period()
        prizes, tot_w = [], 0
        for p in (c.get("prizes") or []):
            try: w = max(0, int(p.get("weight", 0)))
            except Exception: w = 0
            try: st = int(p.get("stock", -1))
            except Exception: st = -1
            tot_w += w
            prizes.append({"name": str(p.get("name", ""))[:24], "note": str(p.get("note", ""))[:40],
                           "weight": w, "stock": st})
        for p in prizes:
            p["pct"] = round(p["weight"] * 100.0 / tot_w, 2) if tot_w else 0.0
        per = LOTDB["periods"].get(pid) or {}
        wins = [{"u": w.get("u", ""), "prize": w.get("prize", ""), "ts": w.get("ts", 0)}
                for w in list(per.get("wins") or [])[-10:]]
        wins.reverse()
        out = {"ok": 1, "enabled": 1 if c.get("enabled") else 0, "cycle": str(c.get("cycle", "weekly")),
               "limit": max(1, min(100, int(c.get("limit", 1) or 1))),
               "prizes": prizes, "period": pid, "next": nxt, "error": err,
               "total": int(per.get("total", 0)), "wins": wins,
               "logged": 1 if usr else 0}
        if usr:
            used = int((per.get("used") or {}).get(usr, 0))
            out["left"] = max(0, out["limit"] - used)
            out["my_total"] = used
        return out
def _admin_lottery():
    """後台全量: 配置+本期統計+跨期中獎名單 (最新 200 條)"""
    with _lot_lock:
        pid, nxt, err = _lot_period()
        allw, all_total = [], 0
        for k, per in LOTDB["periods"].items():
            all_total += int(per.get("total", 0))
            for w in (per.get("wins") or []):
                allw.append({"u": w.get("u", ""), "prize": w.get("prize", ""),
                             "ts": w.get("ts", 0), "period": k})
        allw.sort(key=lambda x: -int(x.get("ts", 0)))
        per = LOTDB["periods"].get(pid) or {}
        return {"ok": 1, "cfg": json.loads(json.dumps(LOTDB["cfg"])), "period": pid,
                "next": nxt, "error": err, "period_total": int(per.get("total", 0)),
                "period_users": len(per.get("used") or {}), "all_total": all_total,
                "wins": allw[:200]}

# ── 祈願紀錄 (阿爾卡那模擬器完成卡, 保存到賬號, 僅記錄) ──
def _arc_rec_clean(r):
    if not isinstance(r, dict):
        return None
    def num(k):
        try:
            return max(0, min(10**9, int(float(r.get(k, 0) or 0))))
        except Exception:
            return 0
    out = {"vk": str(r.get("vk", "") or "")[:12], "name": str(r.get("name", "") or "")[:40],
           "eff": num("eff"), "blessN": num("blessN"), "n": num("n"), "nHum": num("nHum"),
           "nEarn": num("nEarn"), "nSil": num("nSil"), "nInc": num("nInc"),
           "kina": num("kina"), "marks": num("marks")}
    # ts 是毫秒時間戳 (~1.8e12), 不能用 num() 的 10^9 上限 (會被截平, 所有卡變同一 ts)
    try:
        out["ts"] = max(0, min(10**13, int(float(r.get("ts", 0) or 0))))
    except Exception:
        out["ts"] = 0
    try:
        out["rmb"] = round(max(0.0, float(r.get("rmb", 0) or 0)), 1)
    except Exception:
        out["rmb"] = 0.0
    # 加護明細 {加護名: 疊加次數} 與覺醒語 (新紀錄才有, 舊紀錄缺省)
    bl = r.get("bless")
    if isinstance(bl, dict):
        b2 = {}
        for k, v in list(bl.items())[:40]:
            try:
                b2[str(k)[:16]] = max(0, min(999, int(float(v))))
            except Exception:
                continue
        if b2:
            out["bless"] = b2
    # 加護具體數值 {加護名: 數值 或 "Lv+1"} (新紀錄才有)
    bv = r.get("blessV")
    if isinstance(bv, dict):
        b3 = {}
        for k, v in list(bv.items())[:40]:
            if isinstance(v, str) and v.strip():
                b3[str(k)[:16]] = v.strip()[:8]
            else:
                try:
                    b3[str(k)[:16]] = max(0, min(10**6, int(float(v))))
                except Exception:
                    pass
        if b3:
            out["blessV"] = b3
    cv = r.get("conv")
    if isinstance(cv, str) and cv.strip():
        out["conv"] = cv.strip()[:300]
    return out

# ── 管理后台: 站点配置 (系統公告/QQ群) + 管理員判定 ──
SITE_PATH = os.path.join(DST, "site_config.json")
SITE_DEFAULT = {
    "notice": "目前<b>挂單顯示</b>系統存在 BUG，正在努力修復中；<b style=\"color:#7bed9f;\">交易行最低價格正常</b>，可放心参考！",
    "notice_on": 1,
    "qq": "1138195531",
    "qq_hint": "Aion2trade交易行行情①群 · 點擊複製群號, 到 QQ 搜索加入",
    # 主題配色: 僅存管理員自定義的覆蓋值, 空 dict = 全部用預設
    "theme": {},
    # 模塊開關: 1=顯示 0=隱藏
    "modules": {"qqbar": 1, "dlbar": 1, "intro": 1},
    # 前台文字覆蓋: {i18n_key 或 data-edk: 文字}, 空 = 用內建
    "texts": {},
}
THEME_KEYS = ("accent", "blue", "bg", "panel", "txt", "dim")
MODULE_KEYS = ("qqbar", "dlbar", "intro")
_site_lock = threading.Lock()
def _load_site():
    d = dict(SITE_DEFAULT)
    try:
        got = json.load(open(SITE_PATH, encoding="utf-8-sig"))
        if isinstance(got, dict):
            for k in SITE_DEFAULT:
                if k not in got:
                    continue
                v = got[k]
                if k == "modules" and isinstance(v, dict):
                    m = dict(SITE_DEFAULT["modules"])
                    for kk in MODULE_KEYS:
                        m[kk] = 1 if v.get(kk) else 0
                    d[k] = m
                elif k == "theme" and isinstance(v, dict):
                    th = {}
                    for kk in THEME_KEYS:
                        vv = str(v.get(kk, "") or "").strip()
                        if re.match(r"^#[0-9a-fA-F]{6}$", vv):
                            th[kk] = vv.lower()
                    d[k] = th
                elif k == "texts" and isinstance(v, dict):
                    tx = {}
                    for kk, vv in v.items():
                        kk = str(kk)[:40]
                        vv = str(vv)
                        if kk and vv.strip():
                            tx[kk] = vv[:300]
                    d[k] = tx
                else:
                    d[k] = v
    except Exception:
        pass
    return d
SITE = _load_site()
def _save_site():
    try:
        tmp = SITE_PATH + ".tmp"
        json.dump(SITE, open(tmp, "w", encoding="utf-8"))
        os.replace(tmp, SITE_PATH)
    except Exception:
        pass

# ── 廣告 (ads.json: 前台廣告位, 支持鏈接/圖片/影片; 媒體檔存 th_out/ads/) ──
ADS_PATH = os.path.join(DST, "ads.json")
ADS_DIR = os.path.join(DST, "ads")
_ads_lock = threading.Lock()
AD_TYPES = ("link", "image", "video")
AD_POS = ("top", "side", "bottom")
AD_IMG_EXT = ("jpg", "png", "webp", "gif")     # data URL 中的 image/<ext>
AD_VID_EXT = ("mp4", "webm")                   # data URL 中的 video/<ext>
AD_IMG_MAX = 8 * 1024 * 1024                   # 圖片原始位元組上限
AD_VID_MAX = 60 * 1024 * 1024                  # 影片原始位元組上限
def _load_ads():
    try:
        d = json.load(open(ADS_PATH, encoding="utf-8-sig"))
        if isinstance(d, list):
            out = []
            for x in d:
                if not isinstance(x, dict):
                    continue
                t = str(x.get("type", ""))
                if t not in AD_TYPES:
                    continue
                out.append({"id": str(x.get("id", ""))[:20] or secrets.token_hex(6),
                            "type": t,
                            "pos": str(x.get("pos", "top")) if str(x.get("pos", "")) in AD_POS else "top",
                            "title": str(x.get("title", ""))[:60],
                            "url": str(x.get("url", ""))[:500],
                            "media": str(x.get("media", ""))[:100],
                            "enabled": 1 if x.get("enabled", 1) else 0,
                            "created": str(x.get("created", ""))[:19]})
            return out
    except Exception:
        pass
    return []
ADS = _load_ads()
def _save_ads():
    try:
        tmp = ADS_PATH + ".tmp"
        json.dump(ADS, open(tmp, "w", encoding="utf-8"))
        os.replace(tmp, ADS_PATH)
    except Exception:
        pass
def _save_ad_media(kind, data):
    """kind: image|video; data: data:<mime>;base64,xxx。回傳 /ads/<fn> 或空字串"""
    if not data or not isinstance(data, str):
        return ""
    if kind == "image":
        m = re.fullmatch(r"data:image/(jpg|jpeg|png|webp|gif);base64,([A-Za-z0-9+/=]+)", data)
        if not m or len(data) > 11500000:
            return ""
        ext = m.group(1)
        ext = "jpg" if ext == "jpeg" else ext
    else:
        m = re.fullmatch(r"data:video/(mp4|webm);base64,([A-Za-z0-9+/=]+)", data)
        if not m or len(data) > 85000000:
            return ""
        ext = m.group(1)
    try:
        raw = base64.b64decode(m.group(2))
    except Exception:
        return ""
    if not raw or len(raw) > (AD_IMG_MAX if kind == "image" else AD_VID_MAX):
        return ""
    try:
        os.makedirs(ADS_DIR, exist_ok=True)
        fn = secrets.token_hex(8) + "." + ext
        tmp = os.path.join(ADS_DIR, fn + ".tmp")
        with open(tmp, "wb") as f:
            f.write(raw)
        os.replace(tmp, os.path.join(ADS_DIR, fn))
    except Exception:
        return ""
    return "/ads/" + fn
def _ad_del_media(media):
    """刪除廣告媒體檔 (best-effort)"""
    try:
        if media and media.startswith("/ads/") and "/" not in media[5:]:
            fp = os.path.join(ADS_DIR, urllib.parse.unquote(media[5:]))
            if os.path.isfile(fp):
                os.remove(fp)
    except Exception:
        pass
def _is_admin(token):
    """token 有效且賬號带 admin 標記 -> 回賬號名; 否則 None"""
    u = auth_user(token)
    if not u:
        return None
    with _users_lock:
        rec = USERDB["users"].get(u) or {}
    return u if rec.get("admin") else None

# ── 管理后台工具函數 ──
def _tail_lines(path, n):
    """讀檔案尾部最多 n 行 (大檔案安全)"""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            need, data = min(size, 512 * 1024), b""
            while size > 0 and data.count(b"\n") <= n + 1 and len(data) < need:
                step = min(65536, size)
                size -= step
                f.seek(size)
                data = f.read(step) + data
        return data.decode("utf-8", "replace").splitlines()[-n:]
    except Exception as e:
        return ["(讀取失敗: %r)" % e]
def _log_files():
    out = []
    for d in (WS, DST):
        try:
            for fn in sorted(os.listdir(d)):
                if fn.endswith(".log"):
                    p = os.path.join(d, fn)
                    st = os.stat(p)
                    out.append({"name": ("th_out/" if d == DST else "") + fn, "path": p,
                                "size": st.st_size, "mtime": int(st.st_mtime)})
        except Exception:
            pass
    return out
NET_CTRL_PATH = os.path.join(DST, "net_mode_ctrl.json")

def _net_ctrl():
    """后台手动网络模式(按链路独立): {"price":…, "sales":…}, 值 auto/direct/proxy, 由管理面板写入;
    兼容旧格式(单 mode 键=同时作用于两条链路)"""
    try:
        d = json.load(open(NET_CTRL_PATH, encoding="utf-8"))
    except Exception:
        d = {}
    if not isinstance(d, dict):
        d = {}
    legacy = str(d.get("mode") or "auto")
    def one(k):
        m = str(d.get(k) or legacy)
        return m if m in ("auto", "direct", "proxy") else "auto"
    return {"price": one("price"), "sales": one("sales")}

def _nc_tpl(marker):
    """从抓包模板里取指定请求块的 ( headers, body )"""
    t = open(os.path.join(WS, "decrypt_out", "conn946.requests.txt"), encoding="utf-8").read()
    idx = [m.start() for m in re.finditer(r"^(?:GET|POST) ", t, re.M)]
    for i, s in enumerate(idx):
        b = t[s:(idx[i + 1] if i + 1 < len(idx) else len(t))]
        if marker in b.splitlines()[0]:
            head, _, bodypart = b.partition("BODY_JSON:")
            hdrs = {}
            for line in head.splitlines()[1:]:
                if line.startswith("  ") and ":" in line:
                    k, v = line.strip().split(":", 1)
                    hdrs[k.strip().lower()] = v.strip()
            return {k: v for k, v in hdrs.items() if k in
                    ("content-type", "accept", "accept-language", "authorization",
                     "user-agent", "client-context", "client-game-context")}, json.loads(bodypart)
    return None, None

def _net_one(opener, path, body, hdrs, timeout=20):
    """单次NC请求测试, 返回 ok/code/ms/err"""
    t0 = time.time()
    try:
        req = urllib.request.Request("https://api.g.nc.com" + path,
                                     data=json.dumps(body).encode(), headers=hdrs, method="POST")
        with opener.open(req, timeout=timeout) as r:
            r.read()
            return {"ok": True, "code": r.status, "ms": int((time.time() - t0) * 1000), "err": ""}
    except Exception as e:
        return {"ok": False, "code": getattr(e, "code", 0),
                "ms": int((time.time() - t0) * 1000), "err": "%s: %s" % (type(e).__name__, str(e)[:60])}

def _admin_nettest(link=None, via=None):
    """管理面板链路测试: 价格/挂单 两个接口 × 直连/Clash隧道 四种组合;
    link 限定单链路(price/sales), via 限定单出口(direct/proxy), 都可单独只测某一组合"""
    hdrs, body_sum = _nc_tpl("min_unit_price")
    hdrs2, body_pg = _nc_tpl("valid/pages")
    tok = os.path.join(WS, "jwt_pages.txt")
    if not (os.path.exists(tok) and os.path.getsize(tok) > 10):
        tok = os.path.join(WS, "jwt.txt")
    try:
        v = open(tok, encoding="utf-8").read().strip()
        if v:
            hdrs = dict(hdrs or {}); hdrs["authorization"] = v
            hdrs2 = dict(hdrs2 or {}); hdrs2["authorization"] = v
    except OSError:
        pass
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    p7897 = urllib.request.build_opener(urllib.request.ProxyHandler(
        {"https": "http://127.0.0.1:7897", "http": "http://127.0.0.1:7897"}))
    p17897 = urllib.request.build_opener(urllib.request.ProxyHandler(
        {"https": "http://127.0.0.1:17897", "http": "http://127.0.0.1:17897"}))
    out = {}
    if body_sum is not None and link in (None, "price"):
        if via in (None, "direct"):
            out["price_direct"] = _net_one(direct, "/trade/v1.0/sales/valid/summary/min_unit_price", body_sum, hdrs)
        if via in (None, "proxy"):
            out["price_proxy"] = _net_one(p7897, "/trade/v1.0/sales/valid/summary/min_unit_price", body_sum, hdrs)
    if body_pg is not None and link in (None, "sales"):
        body_pg = dict(body_pg); body_pg["game_server_id"] = 70; body_pg["page_no"] = 1
        if via in (None, "direct"):
            out["sales_direct"] = _net_one(direct, "/trade/v1.0/sales/valid/pages", body_pg, hdrs2)
        if via in (None, "proxy"):
            out["sales_proxy"] = _net_one(p17897, "/trade/v1.0/sales/valid/pages", body_pg, hdrs2)
    return out

def _admin_overview():
    now = time.time()
    o = {"ok": 1, "now": int(now)}
    with _visits_lock:
        o["pv"] = VISITS["pv"]; o["uv"] = len(VISITS["ips"]); o["online"] = len(ONLINE)
    with _users_lock:
        o["users"] = len(USERDB["users"]); o["tokens"] = len(USERDB["tokens"])
        o["admins"] = sum(1 for r in USERDB["users"].values() if r.get("admin"))
    o["watch"] = len(WATCH)
    try:  # 采集程序心跳 (th-live)
        st = json.load(open(os.path.join(DST, "live_status.json"), encoding="utf-8"))
        o["feed"] = 1 if (st.get("ok") and now - float(st.get("hb", 0)) < 300) else 0
        o["feed_hb"] = int(float(st.get("hb", 0)))
        o["feed_err"] = str(st.get("err") or "")
        o["net_mode"] = str(st.get("net_mode") or "direct")
        o["net_since"] = int(float(st.get("net_since") or 0))
        o["net_proxy_ok"] = 1 if st.get("net_proxy_ok") else 0
        o["net_probe_t"] = int(float(st.get("net_probe_t") or 0))
        o["net_probe_ok"] = st.get("net_probe_ok")
    except Exception:
        o["feed"] = 0; o["feed_hb"] = 0; o["feed_err"] = "無 live_status.json"
        o["net_mode"] = "direct"; o["net_since"] = 0; o["net_proxy_ok"] = 0
        o["net_probe_t"] = 0; o["net_probe_ok"] = None
    try:  # 直连探针历史统计 (th_live 落盘)
        ph = json.load(open(os.path.join(DST, "probe_history.json"), encoding="utf-8"))
        if isinstance(ph, list):
            o["probe_n"] = len(ph)
            o["probe_ok_n"] = sum(1 for x in ph if x.get("ok"))
            o["probe_hist"] = ph[-6:][::-1]
    except Exception:
        pass
    o.setdefault("probe_n", 0); o.setdefault("probe_ok_n", 0); o.setdefault("probe_hist", [])
    o["sales"] = 1 if (_fb.get("st_ok") and not _fb.get("st_bad") and now >= _fb.get("glob", 0)) else 0
    o["sales_info"] = str(_fb.get("st_err") or _fb.get("st_via") or "")
    try:
        _fb_opener()  # 按当前控制模式即时刷新挂单出口(手动模式无需等下次请求)
    except Exception:
        pass
    o["fb_via"] = "proxy" if _fb.get("via") == "proxy" else "direct"  # 挂单出口: direct/Clash隧道
    o["sales_t"] = int(_fb.get("st_ok") or 0)
    o["net_ctrl"] = _net_ctrl()  # 后台手动网络模式
    with IDX.lock:  # 價格索引
        o["rows"] = IDX.total_rows; o["last_ts"] = IDX.last_ts
        o["items_n"] = len({k for (k, s) in IDX.data})
    for tag, p in (("jina_mtime", JINA_PATH), ("hist_mtime", JINA_HIST_PATH),
                   ("sales_mtime", os.path.join(DST, "sales_latest.csv")),
                   ("csv_mtime", IDX.path), ("csv_size", IDX.path)):
        try:
            o[tag] = int(os.path.getmtime(p)) if tag != "csv_size" else os.path.getsize(p)
        except Exception:
            o[tag] = 0
    try:  # 基納數據條數
        jd = api_jina() or {}
        o["jina_n"] = len(jd.get("data") or jd.get("items") or []) if isinstance(jd, dict) else 0
    except Exception:
        o["jina_n"] = 0
    try:
        du = shutil.disk_usage("/")
        o["disk_total"] = du.total; o["disk_free"] = du.free
    except Exception:
        pass
    try:
        o["uptime"] = int(float(open("/proc/uptime").read().split()[0]))
    except Exception:
        pass
    try:
        for ln in open("/proc/self/status"):
            if ln.startswith("VmRSS"):
                o["rss_kb"] = int(ln.split()[1]); break
    except Exception:
        pass
    for svc in ("th-dashboard", "th-live"):  # systemd 服務狀態
        try:
            r = subprocess.run(["systemctl", "is-active", svc], capture_output=True, timeout=5)
            o[svc] = r.stdout.decode().strip() or "?"
        except Exception:
            o[svc] = "?"
    return o
def _admin_users():
    with _users_lock:
        tokcnt = {}
        for u in USERDB["tokens"].values():
            tokcnt[u] = tokcnt.get(u, 0) + 1
        out = []
        for u, r in USERDB["users"].items():
            out.append({"user": u, "nick": r.get("nick", ""), "email": r.get("email", ""),
                        "created": r.get("created", ""), "watch": len(r.get("watch") or []),
                        "tokens": tokcnt.get(u, 0), "admin": 1 if r.get("admin") else 0,
                        "avatar": r.get("avatar", ""), "birthday": r.get("birthday", "")})
    out.sort(key=lambda x: x["created"] or "")
    out.reverse()
    return out
def _admin_files():
    out = []
    for d, label in ((WS, ""), (DST, "th_out/")):
        try:
            for fn in sorted(os.listdir(d)):
                p = os.path.join(d, fn)
                if os.path.isfile(p):
                    st = os.stat(p)
                    out.append({"name": label + fn, "size": st.st_size, "mtime": int(st.st_mtime)})
                elif fn in ("icons", "avatars"):
                    n = tot = 0
                    try:
                        for f2 in os.listdir(p):
                            n += 1; tot += os.path.getsize(os.path.join(p, f2))
                    except Exception:
                        pass
                    out.append({"name": "%s%s/ (%d 個檔案)" % (label, fn, n), "size": tot,
                                "mtime": int(os.path.getmtime(p))})
        except Exception:
            pass
    out.sort(key=lambda x: -x["size"])
    return out

# ── 郵箱驗證碼 (send_code: 6位碼, 10分鐘有效, 同郵箱60秒冷卻) ──
SMTP_PATH = os.path.join(DST, "smtp_config.json")
EMAIL_CODES = {}          # email -> (code, expire_ts, send_ts, tries)
EMAIL_IPS = {}            # ip -> [最近發送時間戳...] (10分鐘內最多5次)
_email_lock = threading.Lock()
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
def _smtp_cfg():
    try:
        return json.load(open(SMTP_PATH, encoding="utf-8-sig"))
    except Exception:
        return {}
def _send_mail(to, subject, body):
    import smtplib
    from email.header import Header
    from email.mime.text import MIMEText
    cfg = _smtp_cfg()
    host = str(cfg.get("host") or "smtp.qq.com")
    port = int(cfg.get("port") or 465)
    user = str(cfg.get("user") or "")
    pw = str(cfg.get("pass") or "")
    if not user or not pw:
        raise RuntimeError("smtp_not_configured")
    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = "Aion2trade <" + user + ">"
    msg["To"] = to
    with smtplib.SMTP_SSL(host, port, timeout=15) as s:
        s.login(user, pw)
        s.sendmail(user, [to], msg.as_string())
def send_code(email, ip=""):
    """回傳 (ok, errcode_or_None)"""
    email = (email or "").strip().lower()
    if not EMAIL_RE.fullmatch(email) or len(email) > 100:
        return False, "bad_email"
    now = time.time()
    with _email_lock:
        for k in [k for k, v in EMAIL_CODES.items() if v[1] < now]:
            EMAIL_CODES.pop(k, None)
        if ip:
            lst = [x for x in EMAIL_IPS.get(ip, []) if now - x < 600]
            if len(lst) >= 5:
                return False, "ip_limit"
            EMAIL_IPS[ip] = lst + [now]
        rec = EMAIL_CODES.get(email)
        if rec and now - rec[2] < 60:
            return False, "wait"
        code = "%06d" % secrets.randbelow(1000000)
        EMAIL_CODES[email] = (code, now + 600, now, 0)
    try:
        _send_mail(email, "Aion2trade 註冊驗證碼",
            "你好！\n\n你的驗證碼是：" + code + "\n\n10 分鐘內有效。如果不是你本人操作，請忽略此郵件。\n\n-- Aion2trade 交易行行情")
    except Exception as e:
        with _email_lock:
            EMAIL_CODES.pop(email, None)
        print("[smtp_fail] %s -> %s: %r" % (email, (_smtp_cfg().get("host") or "smtp.qq.com"), e), flush=True)
        return False, "smtp_fail"
    return True, None
def verify_code(email, code):
    """驗證并消耗驗證碼; 錯5次作廢"""
    email = (email or "").strip().lower()
    code = (code or "").strip()
    now = time.time()
    with _email_lock:
        rec = EMAIL_CODES.get(email)
        if not rec: return False, "no_code"
        c, exp, st, tries = rec
        if exp < now:
            EMAIL_CODES.pop(email, None)
            return False, "expired"
        if tries >= 5:
            EMAIL_CODES.pop(email, None)
            return False, "too_many"
        EMAIL_CODES[email] = (c, exp, st, tries + 1)
        if c != code: return False, "bad_code"
        EMAIL_CODES.pop(email, None)
        return True, None

def watch_info():
    cm = cat_map()
    return [{"key": k, "name": NAMES.get(k, k), "g": (cm.get(k) or {}).get("g", "")} for k in WATCH]

# ── 訪問統計 (visits.json: 總訪問次數 PV + 獨立IP 人數 UV) ──
VISITS_PATH = os.path.join(DST, "visits.json")
_visits_lock = threading.Lock()
def _load_visits():
    try:
        d = json.load(open(VISITS_PATH, encoding="utf-8"))
        return {"pv": int(d.get("pv", 0)), "ips": [str(x) for x in d.get("ips", [])]}
    except Exception:
        return {"pv": 0, "ips": []}
VISITS = _load_visits()
def visit_count(ip):
    with _visits_lock:
        VISITS["pv"] += 1
        if ip and ip not in VISITS["ips"]:
            VISITS["ips"].append(ip)
        try:
            tmp = VISITS_PATH + ".tmp"
            json.dump(VISITS, open(tmp, "w", encoding="utf-8"))
            os.replace(tmp, VISITS_PATH)
        except Exception:
            pass
        return VISITS["pv"], len(VISITS["ips"])

# 當前在線 (記憶體: ip -> 最近請求時間; 90 秒內有任何請求算在線, 頁面每30秒自動刷新會持續心跳)
ONLINE = {}
ONLINE_WIN = 90
def heartbeat(ip):
    now = time.time()
    with _visits_lock:
        if ip:
            ONLINE[ip] = now
        for k in [k for k, v in ONLINE.items() if now - v > ONLINE_WIN]:
            ONLINE.pop(k, None)
        return len(ONLINE)

# ── 在線客服 (cs.json: 会话列表; 登入用戶以帳號識別, 訪客以 vid 識別) ──
CS_PATH = os.path.join(DST, "cs.json")
_cs_lock = threading.Lock()
def _load_cs():
    try:
        d = json.load(open(CS_PATH, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}
CS = _load_cs()
def _save_cs():
    try:
        tmp = CS_PATH + ".tmp"
        json.dump(CS, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
        os.replace(tmp, CS_PATH)
    except Exception:
        pass

def cs_key(token, vid):
    """會話 key: 登入用戶優先, 否則訪客 vid; 回傳 (key, 顯示名, 是否有效)"""
    usr = auth_user(token or "")
    if usr:
        rec = USERDB["users"].get(usr) or {}
        return "u:" + usr, (rec.get("nick") or usr), True
    if vid and re.fullmatch(r"[A-Za-z0-9_-]{4,40}", str(vid)):
        return "v:" + str(vid), "訪客" + str(vid)[-6:], True
    return "", "", False

def cs_post(key, name, frm, text):
    """追加一條消息; frm: u=訪客, a=管理員。回傳 True=成功"""
    text = str(text or "").strip()[:2000]
    if not key or not text:
        return False
    with _cs_lock:
        conv = CS.get(key)
        if not conv:
            conv = {"name": name, "msgs": [], "ua": 0}
            CS[key] = conv
            if len(CS) > 300:   # 會話上限: 清掉最久沒有活動的
                dead = sorted(CS, key=lambda k: (CS[k]["msgs"][-1]["ts"] if CS[k]["msgs"] else 0))
                for k in dead[:len(CS) - 300]:
                    CS.pop(k, None)
        if name:
            conv["name"] = name
        conv["msgs"].append({"f": frm, "t": text, "ts": time.time()})
        if len(conv["msgs"]) > 800:
            conv["msgs"] = conv["msgs"][-400:]
        if frm == "u":
            conv["ua"] += 1     # 管理員未讀 +1
        _save_cs()
        return True

def cs_poll(key, after):
    """取 after 時間戳之後的消息; after<=0 時回傳最新 30 條"""
    with _cs_lock:
        conv = CS.get(key)
        if not conv:
            return {"ok": 1, "name": "", "msgs": []}
        ms = conv["msgs"]
        out = ms[-30:] if after <= 0 else [m for m in ms if m["ts"] > after][-200:]
        return {"ok": 1, "name": conv.get("name", ""), "msgs": out}

# 官方物品分類 (th_item_catalog.py 產生, 檔案更新時自動hot-reload)
CAT_PATH = os.path.join(DST, "item_catalog.json")
ICON_DIR = os.path.join(DST, "icons")   # 圖標本地快取 (/icon/<id> 按需下載)
_cat = {"mtime": 0, "map": {}}

def cat_map():
    try:
        mt = os.path.getmtime(CAT_PATH)
        if mt != _cat["mtime"]:
            d = json.load(open(CAT_PATH, encoding="utf-8"))
            _cat["mtime"] = mt
            _cat["map"] = {str(k): v for k, v in d.get("items", {}).items()}
    except Exception:
        pass
    return _cat["map"]

def parse_ts(s):
    return time.mktime(time.strptime(s, "%Y-%m-%d %H:%M:%S"))


class Index:
    """price_history_all.csv 增量索引: (key,server) -> 時間升序價格序列 [核心未開源]

    開源版只提供外殼: 增量跟讀 CSV、記憶體內按 (物品,區服) 建索引、
    任意時間窗查詢與重採樣。完整實現見商業版。
    """
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        self.data = {}
        self.offset = 0
        self.total_rows = 0
        self.last_ts = ""
        self._load()

    def _load(self):
        """全量加載 CSV 建索引 (核心未開源)"""

    def _tail(self):
        """增量跟讀: 只讀上次 offset 之後新增的行 (核心未開源)"""

    def series(self, key, sid, hours):
        """查詢物品 key 在區服 sid 近 N 小時的價格序列"""
        return []

    def meta(self):
        """索引元信息 (物品數/最新時間戳等)"""
        return {"ok": 0, "note": "index core not open-sourced"}

    def indices(self):
        """指數總覽 (全場均價指數等)"""
        return []

    def craft(self, keys, sids):
        """批量查詢打造材料的當前價格"""
        return {}

    def index_series(self, sid, tag, hours, bucket):
        """指數走勢序列 (按時間桶聚合)"""
        return []

IDX = Index(os.path.join(DST, "price_history_all.csv"))

# ==================== SEO 二級頁面 (服務端渲染, 給搜索引擎收錄) ====================
# 物品百科 /item/<key> · 物品索引 /item · 價格榜單 /rank · 攻略 /guide
# 全部讀本地索引 (IDX), 不請求 NC; 頁面級內存緩存, 爬蟲再兇也只渲染一次
SITE_HOST = "https://aion2trade.asia"
_SSR_LOCK = threading.Lock()
_SSR_CACHE = {}          # path -> (ts, bytes)
_SSID_NAME = {}
try:
    _SSID_NAME = {int(s): n for s, n in SERVERS}
except Exception:
    pass

def _ssr_get(path, ttl):
    with _SSR_LOCK:
        h = _SSR_CACHE.get(path)
        if h and time.time() - h[0] < ttl:
            return h[1]
    return None

def _ssr_put(path, data):
    with _SSR_LOCK:
        if len(_SSR_CACHE) > 800:
            _SSR_CACHE.clear()
        _SSR_CACHE[path] = (time.time(), data)

def _esc(s):
    return (str(s if s is not None else "")
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))

def _fmt_kinah(p):
    return "{:,}".format(int(round(p)))

def _ssr_page(title, desc, canonical, body, extra_js=""):
    nav = ('<nav class="nav"><a class="brand" href="/"><img src="/logo_icon.png" alt="logo">Aion2交易行行情</a>'
           '<span class="links"><a href="/">行情主頁</a><a href="/rank">價格榜單</a>'
           '<a href="/item">物品百科</a><a href="/guide">攻略說明</a></span></nav>')
    foot = ('<footer>© 2026 aion2trade.asia · '
            '<a href="/item">物品百科</a> · <a href="/rank">價格榜單</a> · <a href="/guide">攻略說明</a> · '
            '<a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener">京ICP备2025111925号-3</a></footer>')
    css = """
:root{color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:#0b1020;color:#dfe6f5;font:14px/1.7 "Microsoft YaHei",system-ui,sans-serif}
a{color:#7fb0ff;text-decoration:none}a:hover{text-decoration:underline}
.wrap{max-width:960px;margin:0 auto;padding:0 16px}
.nav{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;padding:14px 16px;max-width:960px;margin:0 auto;border-bottom:1px solid #1d2742}
.nav .brand{display:flex;align-items:center;gap:8px;font-weight:700;font-size:16px;color:#fff}
.nav .brand img{width:26px;height:26px}
.nav .links a{margin-left:18px;color:#aab8d8}
h1{font-size:22px;margin:18px 0 6px}h2{font-size:17px;margin:26px 0 8px}
.card{background:#121a30;border:1px solid #1d2742;border-radius:10px;padding:16px;margin:14px 0}
.price{font-size:30px;font-weight:700;color:#ffd479}
.up{color:#5ad17f}.dn{color:#ff7a7a}.mut{color:#8494b5;font-size:12px}
table{width:100%;border-collapse:separate;border-spacing:0;background:rgba(18,26,48,.85);border:1px solid #1d2742;border-radius:10px;overflow:hidden}td,th{padding:6px 8px;border-bottom:1px solid #1d2742;text-align:left}
tr:last-child td{border-bottom:none}
.pag{margin:18px 0}.pag a{display:inline-block;padding:4px 10px;margin-right:6px;border:1px solid #2a3558;border-radius:6px}
.itemgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:8px}
.itemgrid a{display:block;padding:8px 10px;background:#121a30;border:1px solid #1d2742;border-radius:8px;color:#dfe6f5}
.itemgrid a:hover{border-color:#3b5998;text-decoration:none}
footer{color:#8494b5;font-size:12px;text-align:center;padding:26px 16px 30px;border-top:1px solid #1d2742;margin-top:30px}
.crumb{font-size:12px;color:#8494b5;margin-top:14px}
.gr-Common{color:#ccd4e2}.gr-Rare{color:#52B35C}.gr-Legend{color:#3D94D8}
.gr-Unique{color:#E9A43A}.gr-Epic{color:#EE6C2A}.gr-Mythic{color:#D33939}.gr-Special{color:#34B798}
/* 搜索框 curvy-earwig-22 (同主页): 錐形漸變光環, 懸停/聚焦旋轉 */
.earch{position:relative;margin:6px 0;max-width:480px}
.earch-main{position:relative}
.earch input{width:100%;background-color:#010201;border:none;height:34px;border-radius:8px;
  color:#fff;padding-inline:40px 12px;font-size:13px;outline:none;position:relative;z-index:1;font-family:inherit}
.earch input::placeholder{color:#c0b9c0}
.earch-layer{position:absolute;overflow:hidden;pointer-events:none;border-radius:12px}
.earch-layer::before{content:"";position:absolute;top:50%;left:50%;width:600px;height:600px;
  background-repeat:no-repeat;background-position:0 0;transition:all 2s}
.earch-glow{inset:-6px;filter:blur(20px);opacity:.35}
.earch-glow::before{transform:translate(-50%,-50%) rotate(60deg);
  background-image:conic-gradient(#000,#402fb5 5%,#000 38%,#000 50%,#cf30aa 60%,#000 87%)}
.earch-dark{inset:-3px;filter:blur(2px)}
.earch-dark::before{transform:translate(-50%,-50%) rotate(82deg);
  background-image:conic-gradient(rgba(0,0,0,0),#18116a,rgba(0,0,0,0) 10%,rgba(0,0,0,0) 50%,#6e1b60,rgba(0,0,0,0) 60%)}
.earch-white{inset:-2px;filter:blur(1.5px);border-radius:8px}
.earch-white::before{transform:translate(-50%,-50%) rotate(83deg);filter:brightness(1.4);
  background-image:conic-gradient(rgba(0,0,0,0) 0%,#a099d8,rgba(0,0,0,0) 8%,rgba(0,0,0,0) 50%,#dfa2da,rgba(0,0,0,0) 58%)}
.earch-border{inset:-1px;filter:blur(.5px);border-radius:9px}
.earch-border::before{transform:translate(-50%,-50%) rotate(70deg);filter:brightness(1.3);
  background-image:conic-gradient(#1c191c,#402fb5 5%,#1c191c 14%,#1c191c 50%,#cf30aa 60%,#1c191c 64%)}
.earch:hover .earch-glow::before{transform:translate(-50%,-50%) rotate(-120deg)}
.earch:hover .earch-dark::before{transform:translate(-50%,-50%) rotate(-98deg)}
.earch:hover .earch-white::before{transform:translate(-50%,-50%) rotate(-97deg)}
.earch:hover .earch-border::before{transform:translate(-50%,-50%) rotate(-110deg)}
.earch-main:focus-within .earch-glow::before{transform:translate(-50%,-50%) rotate(420deg);transition:all 4s}
.earch-main:focus-within .earch-dark::before{transform:translate(-50%,-50%) rotate(442deg);transition:all 4s}
.earch-main:focus-within .earch-white::before{transform:translate(-50%,-50%) rotate(443deg);transition:all 4s}
.earch-main:focus-within .earch-border::before{transform:translate(-50%,-50%) rotate(430deg);transition:all 4s}
.earch-pink{position:absolute;pointer-events:none;width:30px;height:20px;top:6px;left:5px;
  background:#cf30aa;filter:blur(20px);opacity:.8;transition:all 2s;z-index:2}
.earch:hover .earch-pink{opacity:0}
.earch-sicon{position:absolute;left:12px;top:5px;z-index:2;pointer-events:none}
/* From Uiverse.io by risabbir - https://uiverse.io/risabbir/giant-mole-44
   MIT License, Copyright (c) risabbir (R. Sabbir)
   极光渐变打底 (.container 改名 .aurora, absolute 改 fixed 作页面背层) */
.aurora{position:fixed;top:0;left:0;width:100%;height:100%;z-index:-1;
  background:radial-gradient(ellipse at 20% 30%,rgba(138,43,226,.8) 0%,rgba(138,43,226,0) 60%),
    radial-gradient(ellipse at 80% 50%,rgba(0,191,255,.7) 0%,rgba(0,191,255,0) 70%),
    radial-gradient(ellipse at 50% 80%,rgba(50,205,50,.6) 0%,rgba(50,205,50,0) 65%),
    linear-gradient(135deg,#000 0%,#0a0520 100%);
  background-blend-mode:overlay,screen,hard-light;
  overflow:hidden;animation:aurora-drift 25s infinite alternate ease-in-out}
.aurora::before{content:"";position:absolute;width:200%;height:200%;top:-50%;left:-50%;
  background:repeating-linear-gradient(45deg,rgba(255,255,255,.02) 0px,rgba(255,255,255,.02) 1px,transparent 1px,transparent 40px),
    repeating-linear-gradient(-45deg,rgba(255,255,255,.03) 0px,rgba(255,255,255,.03) 1px,transparent 1px,transparent 60px);
  animation:grid-shift 20s linear infinite}
.aurora::after{content:"";position:absolute;width:100%;height:100%;
  background:radial-gradient(circle at center,transparent 70%,rgba(10,5,32,.9) 100%);
  animation:aurora-pulse 8s infinite alternate}
@keyframes aurora-drift{
  0%{background-position:0% 0%,0% 0%,0% 0%;filter:hue-rotate(0deg) brightness(1)}
  50%{background-position:-10% -5%,5% 10%,0% 15%;filter:hue-rotate(30deg) brightness(1.2)}
  100%{background-position:5% 10%,-10% -5%,15% 0%;filter:hue-rotate(60deg) brightness(1)}}
@keyframes grid-shift{0%{transform:translate(0,0)}100%{transform:translate(-50%,-50%)}}
@keyframes aurora-pulse{0%{opacity:.8;transform:scale(1)}50%{opacity:.5;transform:scale(1.05)}100%{opacity:.8;transform:scale(1)}}
@media(prefers-reduced-motion:reduce){.aurora,.aurora::before,.aurora::after{animation:none}}
@media(max-width:600px){.nav .links a{margin-left:12px}}
"""
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>%s</title><meta name="description" content="%s">'
            '<link rel="canonical" href="%s">'
            '<meta property="og:type" content="website"><meta property="og:title" content="%s">'
            '<meta property="og:description" content="%s"><meta property="og:url" content="%s">'
            '<meta property="og:image" content="%s/logo_icon.png">'
            '<style>%s</style></head><body><div class="aurora"></div>%s<div class="wrap">%s</div>%s</body></html>'
            % (_esc(title), _esc(desc), _esc(canonical), _esc(title), _esc(desc), _esc(canonical),
               _esc(SITE_HOST), css, nav, body, foot + ('<script src="/echarts.min.js"></script><script>%s</script>' % extra_js if extra_js else "")))

def _snap_all():
    """全場快照: 每個物品取近7天有更新市場中挂單價最低者 -> {key: (sid, price, count, chg24%|None)}"""
    now = time.time()
    cutoff = now - 86400
    with IDX.lock:
        IDX._tail()
        best = {}
        for (key, sid), d in IDX.data.items():
            if not d["ts"] or now - d["ts"][-1] > 86400 * 7:
                continue
            p = d["p"][-1]
            cur = best.get(key)
            if cur is not None and p >= cur[1]:
                continue
            i = bisect.bisect_left(d["ts"], cutoff)
            base = d["p"][i] if i < len(d["ts"]) else None
            chg = (p - base) / base * 100.0 if base else None
            best[key] = (sid, p, (d["c"][-1] if d["c"] else 0), chg)
        return best

def _item_index_list():
    """有行情的物品列表 (10分鐘緩存): [[key, name, c1, c2, price, count], ...] 按分類+名排序"""
    hit = _ssr_get("/__itemlist", 600)
    if hit is not None:
        return json.loads(hit)
    cm = cat_map()
    snap = _snap_all()
    lst = []
    for key, (sid, p, c, chg) in snap.items():
        v = cm.get(key) or {}
        lst.append([key, v.get("n") or NAMES.get(key, key), v.get("c1") or "其他", v.get("c2") or "未分類", p, c, v.get("lv"), v.get("g")])
    lst.sort(key=lambda x: (x[2], x[3], x[1]))
    data = json.dumps(lst, ensure_ascii=False).encode("utf-8")
    _ssr_put("/__itemlist", data)
    return lst

def _item_detail(key):
    """單物品明細 (全在 IDX.lock 內算): None=無任何價格數據"""
    now = time.time()
    with IDX.lock:
        IDX._tail()
        cands = [(s, d) for (k, s), d in IDX.data.items() if k == key and d["ts"]]
        if not cands:
            return None
        fresh = [x for x in cands if now - x[1]["ts"][-1] <= 86400 * 7] or cands
        sid, d = min(fresh, key=lambda x: x[1]["p"][-1])
        i0 = bisect.bisect_left(d["ts"], now - 86400 * 30)
        i24 = bisect.bisect_left(d["ts"], now - 86400)
        base = d["p"][i24] if i24 < len(d["ts"]) else None
        lastp = d["p"][-1]
        win = list(zip(d["ts"][i0:], d["p"][i0:], d["c"][i0:]))
        step = max(1, (len(win) + 399) // 400)
        chart = [[int(t) * 1000, round(p), c] for t, p, c in win[::step]]
        if win and chart[-1][0] != int(win[-1][0]) * 1000:
            chart.append([int(win[-1][0]) * 1000, round(win[-1][1]), win[-1][2]])
        return {
            "sid": sid, "srv": _SSID_NAME.get(sid, "服務器%d" % sid),
            "last_p": lastp, "last_c": (d["c"][-1] if d["c"] else 0),
            "last_ts": time.strftime("%Y-%m-%d %H:%M", time.localtime(d["ts"][-1])),
            "chg": (lastp - base) / base * 100.0 if base else None,
            "lo": min(p for _, p, _ in win) if win else None,
            "hi": max(p for _, p, _ in win) if win else None,
            "chart": chart,
        }

def _ssr_item_page(key):
    """物品百科詳情頁: (status, html)"""
    ck = "/item/" + key
    hit = _ssr_get(ck, 300)
    if hit is not None:
        return 200, hit
    cm = cat_map().get(key) or {}
    name = cm.get("n") or NAMES.get(key, "")
    det = _item_detail(key)
    if not name and not det:
        return 404, b"item not found"
    if not name:
        name = key
    js = ""
    if det:
        chg_s = ""
        if det["chg"] is not None:
            cls = "up" if det["chg"] >= 0 else "dn"
            arrow = "↑" if det["chg"] >= 0 else "↓"
            chg_s = ' <span class="%s">%s%.2f%%</span>' % (cls, arrow, abs(det["chg"]))
        intro = ('<div class="card"><span class="price">%s 基納</span>%s'
                 '<div class="mut">%s · 当前挂单 %d 笔 · 数据更新 %s</div>'
                 '<div class="mut">30天最低 %s · 30天最高 %s</div></div>'
                 % (_fmt_kinah(det["last_p"]), chg_s, _esc(det["srv"]), det["last_c"],
                    det["last_ts"], _fmt_kinah(det["lo"]), _fmt_kinah(det["hi"])))
        para = ('<p>%s 是《Aion 2》(永恆之塔2) 交易行中的物品。'
                % name)
        if cm.get("lv") is not None:
            para += '物品等级 %s' % cm["lv"]
            if cm.get("elv") is not None:
                para += ', 装备等级限制 %s' % cm["elv"]
            para += '。'
        para += ('当前<b>%s</b>有全场最低挂单单价 '
                 '<b>%s 基纳</b>, 共 %d 笔挂单。'
                 % (_esc(det["srv"]), _fmt_kinah(det["last_p"]), det["last_c"]))
        if det["chg"] is not None:
            para += '与24小时前相比, 最低单价%s了 %.2f%%。' % ("上涨" if det["chg"] >= 0 else "下跌", abs(det["chg"]))
        para += ('过去30天最低价 %s 基纳, 最高价 %s 基纳。本页提供 %s 的历史价格走势图与实时行情, '
                 '数据由采集程序定时从 NC 官方交易行 API 抓取, 覆盖世界市场与各区域兑换所。</p>'
                 % (_fmt_kinah(det["lo"]), _fmt_kinah(det["hi"]), name))
        chart_html = '<div class="card" id="ichart" style="height:320px"></div>'
        js = ('var el=document.getElementById("ichart");'
              'if(el&&window.echarts){var ch=echarts.init(el);'
              'ch.setOption({backgroundColor:"transparent",grid:{left:60,right:16,top:24,bottom:30},'
              'xAxis:{type:"time"},yAxis:{type:"value",scale:true},'
              'tooltip:{trigger:"axis"},'
              'series:[{type:"line",showSymbol:false,data:%s,lineStyle:{width:2},areaStyle:{opacity:.15}}]});'
              'window.addEventListener("resize",function(){ch.resize()});}' % json.dumps(det["chart"]))
        body = intro + chart_html + para
    else:
        body = '<div class="card mut">该物品暂无价格数据 (可能近期交易行没有挂单)。</div>'
    # 同類相關物品 (最多12個, 鏈接內鏈)
    rel = ""
    c2 = cm.get("c2")
    if c2:
        try:
            lst = [x for x in _item_index_list() if x[3] == c2 and x[0] != key][:12]
            if lst:
                rel = '<h2>同類物品</h2><div class="itemgrid">' + "".join(
                    '<a href="/item/%s"><img src="/icon/%s" width="22" height="22" loading="lazy" style="vertical-align:-5px" alt=""> <span class="gr-%s">%s</span><span class="mut"> · %s基納</span></a>'
                    % (_esc(x[0]), _esc(x[0]), _esc(x[7] or "Common"), _esc(x[1]), _fmt_kinah(x[4]))
                    for x in lst) + "</div>"
        except Exception:
            pass
    meta_line = " · ".join(x for x in (cm.get("c1"), cm.get("c2"), cm.get("g")) if x)
    if cm.get("lv") is not None:
        meta_line += " · 物品等级 %s" % cm["lv"]
    if cm.get("elv") is not None:
        meta_line += " · 装备等级 %s" % cm["elv"]
    head = ('<div class="crumb"><a href="/">首页</a> &raquo; <a href="/item">物品百科</a> &raquo; %s</div>'
            '<h1><img src="/icon/%s" width="28" height="28" style="vertical-align:-6px" alt="%s"> <span class="gr-%s">%s</span></h1>'
            '<div class="mut">%s</div>'
            % (_esc(name), key, _esc(name), _esc(cm.get("g") or "Common"), _esc(name), _esc(meta_line)))
    full = _ssr_page(
        "%s价格 - Aion2交易行行情" % name,
        ("%s 当前最低挂单价 %s 基纳%s, 挂单 %d 笔 - 30天价格走势图"
         % (name, _fmt_kinah(det["last_p"]),
            (", 24小时%s%.1f%%" % ("上涨" if det["chg"] >= 0 else "下跌", abs(det["chg"]))) if det["chg"] is not None else "",
            det["last_c"])) if det else ("%s 的物品资料与价格行情 - Aion2交易行行情" % name),
        SITE_HOST + "/item/" + key,
        head + body + rel, extra_js=js)
    data = full.encode("utf-8")
    _ssr_put(ck, data)
    return 200, data

def _ssr_item_index(page, kw=""):
    """物品百科索引 (分頁, 每頁200個; kw=名称关键词搜索)"""
    page = max(1, page)
    kw = (kw or "").strip()[:40]
    ck = "/item%s?p=%d" % (("?q=" + urllib.parse.quote(kw)) if kw else "", page)
    hit = _ssr_get(ck, 600)
    if hit is not None:
        return 200, hit
    lst = _item_index_list()
    if kw:
        klow = kw.lower()
        lst = [x for x in lst if klow in x[1].lower() or klow in x[0]]
    per = 200
    npages = max(1, (len(lst) + per - 1) // per)
    page = min(page, npages)
    seg = lst[(page - 1) * per: page * per]
    rows = "".join(
        '<a href="/item/%s"><img src="/icon/%s" width="22" height="22" loading="lazy" style="vertical-align:-5px" alt=""> <span class="gr-%s">%s</span>'
        '<div class="mut">%s · %s · %s基納 · %d笔%s</div></a>'
        % (_esc(x[0]), _esc(x[0]), _esc(x[7] or "Common"), _esc(x[1]), _esc(x[2]), _esc(x[3]),
           _fmt_kinah(x[4]), x[5], (" · 物品Lv.%s" % x[6]) if len(x) > 6 and x[6] else "") for x in seg)
    qs = ("?q=" + urllib.parse.quote(kw)) if kw else ""
    pag = '<div class="pag">'
    if page > 1:
        base = (qs + "&p=%d") if (qs and page - 1 > 1) else (qs or ("?p=%d" % (page - 1)))
        if qs and page - 1 == 1:
            base = qs
        pag += '<a href="/item%s">← 上一页</a>' % base
    pag += '<span class="mut">第 %d / %d 页 · %s</span>' % (page, npages, ("找到 %d 个匹配物品" % len(lst)) if kw else ("%d 个有行情的物品" % len(lst)))
    if page < npages:
        pag += ' <a href="/item%s%s">下一页 →</a>' % (qs, "&p=%d" % (page + 1) if qs else "?p=%d" % (page + 1))
    pag += "</div>"
    if kw and not lst:
        rows = '<div class="mut" style="margin:18px 0">没有找到「%s」相关的物品, 换个关键词试试。</div>' % _esc(kw)
    form = ('<form method="get" action="/item">'
            '<div class="earch">'
            '<div class="earch-layer earch-glow"></div>'
            '<div class="earch-layer earch-dark"></div>'
            '<div class="earch-layer earch-dark"></div>'
            '<div class="earch-layer earch-dark"></div>'
            '<div class="earch-layer earch-white"></div>'
            '<div class="earch-layer earch-border"></div>'
            '<div class="earch-main">'
            '<input name="q" value="%s" placeholder="搜索物品名稱或 ID…" autocomplete="off">'
            '<div class="earch-pink"></div>'
            '<div class="earch-sicon">'
            '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" fill="none">'
            '<circle stroke="url(#ssreg1)" r="8" cy="11" cx="11"></circle>'
            '<line stroke="url(#ssreg2)" y2="16.65" y1="22" x2="16.65" x1="22"></line>'
            '<defs>'
            '<linearGradient gradientTransform="rotate(50)" id="ssreg1"><stop stop-color="#f8e7f8" offset="0%%"></stop><stop stop-color="#b6a9b7" offset="50%%"></stop></linearGradient>'
            '<linearGradient id="ssreg2"><stop stop-color="#b6a9b7" offset="0%%"></stop><stop stop-color="#837484" offset="50%%"></stop></linearGradient>'
            '</defs></svg></div>'
            '</div></div></form>' % _esc(kw))
    full = _ssr_page(
        ("搜索「%s」 - 物品百科 - Aion2交易行行情" % kw) if kw else "物品百科 - Aion2交易行行情",
        ("Aion2 交易行物品搜索「%s」: %d 个匹配物品的价格与走势。" % (kw, len(lst))) if kw
        else "Aion2 全物品价格百科: %d 个有行情物品的当前最低挂单价、挂单数量与30天价格走势。" % (len(_item_index_list())),
        SITE_HOST + "/item",
        '<h1>物品百科</h1><div class="mut">收录当前交易行有挂单的全部物品, 按分类排列; 点进物品页看价格走势图。</div>'
        + form + '<div class="itemgrid" style="margin-top:14px">%s</div>%s' % (rows, pag))
    data = full.encode("utf-8")
    _ssr_put(ck, data)
    return 200, data

def _ssr_rank():
    """價格榜單: 漲幅榜/跌幅榜/挂单量榜"""
    hit = _ssr_get("/rank", 600)
    if hit is not None:
        return 200, hit
    snap = _snap_all()
    cm = cat_map()
    rows = []
    for key, (sid, p, c, chg) in snap.items():
        v = cm.get(key) or {}
        rows.append((key, v.get("n") or NAMES.get(key, key), v.get("c1") or "其他", p, c, chg, v.get("g")))
    with_chg = [x for x in rows if x[5] is not None]
    up = sorted(with_chg, key=lambda x: -x[5])[:50]
    dn = sorted(with_chg, key=lambda x: x[5])[:50]
    vol = sorted(rows, key=lambda x: -x[4])[:50]
    def table(lst, chg_col):
        out = ['<table><tr><th>#</th><th>物品</th><th>分类</th><th>最低价(基纳)</th>'
               + ('<th>24小时</th>' if chg_col else '<th>挂单数</th>') + '<th>挂单数</th></tr>']
        for i, (key, name, c1, p, c, chg, g) in enumerate(lst, 1):
            mid = ('<span class="%s">%s%.2f%%</span>' % ("up" if chg >= 0 else "dn", "↑" if chg >= 0 else "↓", abs(chg))) if chg_col else str(c)
            out.append('<tr><td>%d</td><td><a href="/item/%s"><span class="gr-%s">%s</span></a></td><td class="mut">%s</td>'
                       '<td>%s</td><td>%s</td><td>%d</td></tr>' % (i, key, _esc(g or "Common"), _esc(name), _esc(c1), _fmt_kinah(p), mid, c))
        out.append("</table>")
        return "".join(out)
    full = _ssr_page(
        "价格榜单 - Aion2交易行行情",
        "Aion2 交易行价格榜单: 24小时涨幅榜、跌幅榜与挂单量榜, 全场最低价一览。",
        SITE_HOST + "/rank",
        '<h1>价格榜单</h1><div class="mut">每10分钟更新 · 价格为近7天有更新市场中的全场最低挂单单价</div>'
        '<h2>📈 24小时涨幅榜</h2>%s<h2>📉 24小时跌幅榜</h2>%s<h2>📦 挂单量榜</h2>%s'
        % (table(up, 1), table(dn, 1), table(vol, 0)))
    data = full.encode("utf-8")
    _ssr_put("/rank", data)
    return 200, data

_GUIDE_HTML = """<h1>攻略与说明</h1>
<h2>这个站是什么</h2><p>aion2trade.asia 是《Aion 2》(永恆之塔2) 的交易行行情站: 采集程序定时抓取 NC 官方交易行 API,
统计世界市场与各区域兑换所每个物品的最低挂单价、挂单数量, 提供实时行情、价格指数、打造成本计算与物品百科。</p>
<h2>交易行买卖指引</h2><p>买家: 在交易行按名称或分类搜索, 按单价排序, 注意区分物品品质与是否可交易 (绑定物品无法上架)。
卖家: 挂单价低于当前最低价才有竞争力; 成交后收取少量手续费, 定价时可参考本站的30天走势图避开高峰。</p>
<h2>行情工具用法</h2><p>主页可选择市场 (世界市场/各区域兑换所), 搜索物品看价格曲线; 注册账号可加自选监控价格;
「打造计算」页输入配方一键算出当前备齐材料所需基纳; 价格指数反映全场均价的24小时涨跌。</p>
<h2>基纳汇率</h2><p>基纳汇率页汇总各货币与基纳的比价数据, 供跨服交易与搬砖参考, 数据定期更新。</p>
<h2>抽奖规则</h2><p>注册用户可以参加站内抽奖: 按周期 (每日/每周) 开奖, 奖品有库存限制, 抽完即止;
中奖名单公布在抽奖面板, 每个周期内每个账号限抽一次。</p>
<h2>常见问题</h2><p>Q: 数据多久更新? A: 世界市场每分钟一批, 兑换所每6分钟一批; 页面30秒自动刷新。
Q: 价格为什么和游戏里不一样? A: 本站统计的是「最低挂单单价」, 与交易行默认排序可能略有时间差。
Q: 可以转载数据吗? A: 保留来源链接即可自由使用。</p>"""

def _ssr_guide():
    hit = _ssr_get("/guide", 3600)
    if hit is not None:
        return 200, hit
    full = _ssr_page(
        "攻略与说明 - Aion2交易行行情",
        "Aion2 交易行行情站使用说明: 买卖指引、行情工具、基纳汇率、抽奖规则与常见问题。",
        SITE_HOST + "/guide", _GUIDE_HTML)
    data = full.encode("utf-8")
    _ssr_put("/guide", data)
    return 200, data

def _ssr_route(u, q):
    """SEO 二級頁面總路由: 回傳 (status, html_bytes); 不匹配回 404"""
    if u.path == "/rank":
        return _ssr_rank()
    if u.path == "/guide":
        return _ssr_guide()
    if u.path == "/item":
        try:
            page = int((q.get("p") or ["1"])[0])
        except ValueError:
            page = 1
        kw = (q.get("q") or [""])[0]
        return _ssr_item_index(page, kw)
    m = re.fullmatch(r"/item/(\d{5,12})", u.path)
    if m:
        return _ssr_item_page(m.group(1))
    return 404, b"not found"

def _sitemap_xml():
    """動態 sitemap: 靜態頁 + 全部物品頁 (6小時緩存)"""
    hit = _ssr_get("/sitemap.xml", 21600)
    if hit is not None:
        return hit
    try:
        lst = _item_index_list()
    except Exception:
        lst = []
    urls = ["/", "/rank", "/item", "/guide"]
    npages = max(1, (len(lst) + 199) // 200)
    urls += ["/item?p=%d" % i for i in range(2, npages + 1)]
    urls += ["/item/%s" % x[0] for x in lst]
    lm = time.strftime("%Y-%m-%d")
    body = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "".join("<url><loc>%s%s</loc><lastmod>%s</lastmod></url>\n" % (SITE_HOST, x, lm) for x in urls)
            + "</urlset>\n")
    data = body.encode("utf-8")
    _ssr_put("/sitemap.xml", data)
    return data

# ---- 基纳比价: jina_scrape.py 定期抓取写入 jina_data.json, 这里按 mtime 缓存 ----
JINA_PATH = os.path.join(WS, "jina_data.json")
# ---- 愛發電打賞 (Open API, 5分鐘緩存, 只讀; 令牌用環境變量注入, 不開源到庫裡) ----
AFD_UID = os.environ.get("AFD_UID", "")
AFD_TOKEN = os.environ.get("AFD_TOKEN", "")
_afd = {"ts": 0.0, "data": None}
_afd_lock = threading.Lock()

# ---- per-IP 限流 (防爬蟲): 滑動60秒視窗, API嚴格/靜寬 ----
_RL_LOCK = threading.Lock()
_RL = {}  # ip -> [window內計數, window起始時間]
# Cloudflare 官方 IPv4 段: 只有 REMOTE_ADDR 在這些段(或內網)才信任轉發標頭, 防止偽造 XFF 繞過限流
_CF_NETS = tuple(ipaddress.ip_network(x) for x in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22",
    "141.101.64.0/18", "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20",
    "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
    "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22"))

def _afd_call(path, params):
    ts = int(time.time())
    ps = json.dumps(params, ensure_ascii=False, separators=(",", ":"))
    sig = hashlib.md5((AFD_TOKEN + "params" + ps + "ts" + str(ts) + "user_id" + AFD_UID).encode()).hexdigest()
    body = json.dumps({"user_id": AFD_UID, "params": ps, "ts": ts, "sign": sig}).encode()
    req = urllib.request.Request("https://ifdian.net/api/open" + path, data=body,
                                 headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0 (Aion2trade)"})
    r = json.loads(urllib.request.urlopen(req, timeout=12).read().decode("utf-8", "replace"))
    if r.get("ec") != 200:
        raise RuntimeError(str(r.get("em") or "afdian error"))
    return r.get("data") or {}

def _tips_data():
    with _afd_lock:
        if _afd["data"] is not None and time.time() - _afd["ts"] < 300:
            return _afd["data"]
    try:
        orders, page, total = [], 1, None
        while page <= 10 and (total is None or page <= total):
            d = _afd_call("/query-order", {"page": page, "per_page": 50})
            total = int(d.get("total_page") or 0)
            for o in d.get("list", []):
                if int(o.get("status") or 0) not in (0, 2):  # 0/2 = 退款/关闭 不计
                    orders.append({
                        "name": (o.get("user_private_id") or "").strip(),
                        "amount": o.get("show_amount") or str(o.get("total_amount") or ""),
                        "ts": int(o.get("create_time") or 0),
                        "plan": o.get("plan_title") or "",
                        "msg": (o.get("remark") or "").strip(),
                    })
            page += 1
        sp = _afd_call("/query-sponsor", {"page": 1, "per_page": 1})
        data = {"ok": 1, "orders": orders[:100],
                "count": int(sp.get("total_count") or len(orders)),
                "sum": round(sum(float(o["amount"] or 0) for o in orders), 2)}
    except Exception as e:
        data = _afd["data"]
        if data is None:
            data = {"ok": 0, "error": str(e)[:200], "orders": [], "count": 0, "sum": 0}
    if data.get("ok"):
        _afd["ts"] = time.time()
        _afd["data"] = data
    return data

_jina_cache = {"mtime": -1.0, "data": None}
_jina_lock = threading.Lock()

def api_jina():
    """返回基纳比价数据; 文件不存在/解析失败返回 None"""
    try:
        mt = os.path.getmtime(JINA_PATH)
    except OSError:
        return None
    with _jina_lock:
        if mt != _jina_cache["mtime"]:
            try:
                d = json.load(open(JINA_PATH, encoding="utf-8"))
                _jina_cache["mtime"] = mt
                _jina_cache["data"] = d
            except Exception:
                return _jina_cache["data"]  # 半写入状态 -> 回旧缓存
        return _jina_cache["data"]

# ---- 基纳大盤: 全場總匯率 (sumamount萬/sumprice元) + 24時漲跌 (jina_scrape.py 每輪寫快照到 jina_hist.json) ----
JINA_HIST_PATH = os.path.join(WS, "jina_hist.json")

def api_jina_index():
    """返回 {ok, v:全場匯率(萬/元), n:條數, chg:24時漲跌%, updated}; 無數據 ok=0"""
    d = api_jina()
    if not d or not isinstance(d.get("items"), list):
        return {"ok": 0, "error": "no data"}
    items = d["items"]
    amt = sum(float(x.get("amount") or 0) for x in items)
    pri = sum(float(x.get("price") or 0) for x in items)
    v = round(amt / pri, 2) if pri > 0 else None
    chg = None
    try:
        hist = json.load(open(JINA_HIST_PATH, encoding="utf-8"))
        if isinstance(hist, list) and len(hist) >= 2 and v:
            cutoff = time.time() - 86400
            base = None
            for h in sorted(hist, key=lambda h: h.get("ts") or ""):  # 升序; 取 <=24時前 的最後一個快照
                try:
                    if parse_ts(h["ts"]) <= cutoff and h.get("v"):
                        base = h
                    else:
                        break
                except (KeyError, ValueError):
                    continue
            if base:
                chg = round((v - base["v"]) / base["v"] * 100.0, 2)
    except Exception:
        pass
    return {"ok": 1, "v": v, "n": len(items), "chg": chg, "updated": d.get("updated", "")}

# ---- 当前挂单: th_live 每~30分钟全市场×全物品抓完整挂单页写入 sales_latest.csv,
# 这里只读快照; 文件更新后按 (key,sid) 分组缓存, 避免每次请求全表扫描 ----
_sales_cache = {"mtime": -1.0, "groups": {}}
_sales_lock = threading.Lock()

def api_sales(key, sid):
    p = os.path.join(DST, "sales_latest.csv")
    rows = []
    try:
        mt = os.path.getmtime(p)
        with _sales_lock:
            if mt != _sales_cache["mtime"]:
                groups = {}
                with open(p, encoding="utf-8-sig", newline="") as f:
                    for r in csv.DictReader(f):
                        groups.setdefault((r.get("game_item_key", ""), str(r.get("game_server_id"))), []).append(r)
                _sales_cache["mtime"] = mt
                _sales_cache["groups"] = groups
            rows = _sales_cache["groups"].get((str(key), str(sid)), [])
    except OSError:
        pass
    # 快照太旧就不信 (BATCH_PAGES 已停 -> 快照不会再更新): 优先实时抓, 抓不到才退回旧快照
    if rows and str(key).isdigit() and str(sid).isdigit() and time.time() - mt > 1800:
        live = _fb_get(key, sid)
        if live:
            rows = live
    # 兜底: 快照里没有 -> 临时向NC实时抓一次 (缓存30分钟/并发合并/限速3次秒/被封全局冷却)
    if not rows and str(key).isdigit() and str(sid).isdigit():
        rows = _fb_get(key, sid)
    return sorted(rows, key=lambda r: float(r.get("unit_price") or 0))

# ---- 挂单兜底实时抓取: NC被封时自动冷却, 解封后自动恢复, 无需人工干预 ----
_FB_TTL, _FB_NEG_TTL, _FB_MIN_INTERVAL, _FB_MAXPAGES = 1800, 120, 1 / 3, 5
_fb = {"cache": {}, "neg": {}, "inflight": {}, "next": 0.0, "glob": 0.0, "tmpl": None, "names": None}
_fb_clock = threading.Lock()


class _FBBLOCK(Exception):
    """上游返回驗證失敗時拋出, 觸發冷卻"""

def _fb_template():
    """構造上游請求模板 (核心未開源)"""
    return None

def _fb_opener():
    """帶特徵頭的 opener (核心未開源)"""
    return urllib.request.build_opener()

def _fb_nc(key, sid):
    """實時抓取某物品某區服的挂單 (含冷卻/並發合併/負緩存, 核心未開源)"""
    return None

def _fb_get(key, sid):
    """缓存优先的挂单读取 (核心未開源)"""
    return None

def _fb_probe_loop():
    """後台探測循環: 每30分鐘探一輪, 失敗轉冷卻, 解封自動恢復 (核心未開源)"""
    return

def _rl_check(ip, limit, kind):
    """kind: "api" 或 "web" — 兩類獨立計數, 避免圖檔等靜態請求把 API 額度吃掉"""
    now = time.time()
    with _RL_LOCK:
        if len(_RL) > 200000:  # 防記憶體膨脹: 清掉過期条目
            for k in [k for k, v in _RL.items() if now - v[1] > 120]:
                _RL.pop(k, None)
        e = _RL.get((ip, kind))
        if e is None or now - e[1] > 60:
            _RL[(ip, kind)] = [1, now]
            return True
        e[0] += 1
        return e[0] <= limit

# ---- 配方資料 (拆自 HTML 內嵌塊): 啟動時載入, /api/data/* 按需提供 ----
def _load_data_json(fn):
    try:
        return json.load(open(os.path.join(WS, fn), encoding="utf-8"))
    except Exception:
        return None

DATA_CRAFT = _load_data_json("data_craft.json")
DATA_INHERIT = _load_data_json("data_inherit.json")

# ---- /api/data/* 工作階段 token: 首頁渲染時簽發, 30分鐘有效, 防裸 curl 整包扒資料 ----
_DT_LOCK = threading.Lock()
_DT = {}  # token -> 到期時間戳


def _dt_issue():
    tok = secrets.token_hex(16)
    now = time.time()
    with _DT_LOCK:
        if len(_DT) > 50000:  # 防膨脹: 清掉過期条目
            for k in [k for k, v in _DT.items() if v < now]:
                _DT.pop(k, None)
        _DT[tok] = now + 1800
    return tok


def _dt_ok(tok):
    if not tok:
        return False
    with _DT_LOCK:
        e = _DT.get(tok)
        return bool(e and e > time.time())

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _peer_ip(self):
        """真實客户端IP: 直連用 REMOTE_ADDR; 經內網代理/Cloudflare 才信任轉發標頭"""
        remote = self.client_address[0]
        try:
            _ra = ipaddress.ip_address(remote)
            _trusted = _ra.is_private or any(_ra in _n for _n in _CF_NETS)
        except ValueError:
            _trusted = False
        if _trusted:
            for _h in ("Cf-Connecting-Ip", "X-Forwarded-For"):
                _v = (self.headers.get(_h) or "").split(",")[0].strip()
                if _v:
                    try:
                        ipaddress.ip_address(_v)
                        return _v
                    except ValueError:
                        pass
        return remote

    def _rl_gate(self):
        """回傳 False = 已回 429, 呼叫端應直接 return"""
        kind = "api" if self.path.startswith("/api/") else "web"
        limit = 180 if kind == "api" else 600
        if _rl_check(self._peer_ip(), limit, kind):
            return True
        body = "429 Too Many Requests - 請稍後再試 (每IP每分鐘 API 180次/其他 600次)".encode("utf-8")
        self.send_response(429)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Retry-After", "60")
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass
        return False

    def _send(self, code, ctype, body):
        # 大响应 (如 /api/jina 2MB+) 启用 gzip: 中文JSON压缩率约85%, 手机加载快很多
        if len(body) > 1024 and "gzip" in (self.headers.get("Accept-Encoding") or ""):
            body = gzip.compress(body, 6)
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Vary", "Accept-Encoding")
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj):
        self._send(200, "application/json; charset=utf-8", json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _icon(self, iid):
        """物品圖標: 本地快取 th_out/icons/<id>.<ext>, 無則從官方 CDN 下載 (按需)"""
        if not re.fullmatch(r"\d{5,12}", iid):
            self._send(404, "text/plain; charset=utf-8", b"bad id")
            return
        url = ((cat_map().get(iid) or {}).get("img") or "").strip()
        ext = ".png"
        m = re.search(r"\.(png|jpe?g|webp|gif)(?:[?/]|$)", url, re.I)
        if m:
            ext = "." + m.group(1).lower().replace("jpeg", "jpg")
        fp = os.path.join(ICON_DIR, iid + ext)
        if not os.path.exists(fp):
            if not url:
                self._send(404, "text/plain; charset=utf-8", b"no icon")
                return
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                data = urllib.request.urlopen(req, timeout=10).read()
                os.makedirs(ICON_DIR, exist_ok=True)
                tmp = f"{fp}.{threading.get_ident()}.tmp"
                with open(tmp, "wb") as f:
                    f.write(data)
                os.replace(tmp, fp)
            except Exception:
                self._send(404, "text/plain; charset=utf-8", b"fetch failed")
                return
        ctype = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}.get(ext[1:], "application/octet-stream")
        try:
            data = open(fp, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "public, max-age=604800")
            self.end_headers()
            self.wfile.write(data)
        except BrokenPipeError:
            pass

    def do_POST(self):
        if not self._rl_gate():
            return
        u = urllib.parse.urlparse(self.path)
        try:
            if u.path == "/api/watch/set":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                key = str(body.get("key", ""))
                on = bool(body.get("on"))
                with _watch_lock:
                    if on and key and key not in WATCH:
                        WATCH.append(key)
                    if not on and key in WATCH:
                        WATCH.remove(key)
                    try:
                        json.dump(WATCH, open(WATCH_PATH, "w", encoding="utf-8"))
                    except Exception:
                        pass
                self._json({"ok": 1, "watch": watch_info()})
            elif u.path == "/api/cs/send":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                key, name, ok = cs_key(str(body.get("token") or ""), str(body.get("vid") or ""))
                if not ok:
                    self._json({"ok": 0, "error": "bad_vid"})
                elif not cs_post(key, name, "u", body.get("text")):
                    self._json({"ok": 0, "error": "empty"})
                else:
                    self._json({"ok": 1})
            elif u.path == "/api/auth/send_code":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                _xff = self.headers.get("X-Forwarded-For", "")
                _ip = _xff.split(",")[0].strip() if _xff else self.client_address[0]
                ok, err = send_code(str(body.get("email", "")), _ip)
                self._json({"ok": 1} if ok else {"ok": 0, "error": err})
            elif u.path in ("/api/auth/register", "/api/auth/login", "/api/auth/logout"):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                usr = str(body.get("user", ""))
                pw = str(body.get("pw", ""))
                tok = str(body.get("token", ""))
                if u.path == "/api/auth/logout":
                    auth_logout(tok)
                    self._json({"ok": 1})
                else:
                    if u.path == "/api/auth/register":
                        ok, res = auth_register(usr, pw, str(body.get("email", "")), str(body.get("code", "")),
                                                str(body.get("nick", "")), str(body.get("avatar", "")))
                    else:
                        ok, res = auth_login(usr, pw)
                    if ok:
                        with _users_lock:
                            rec = USERDB["users"].get(usr) or {}
                        self._json({"ok": 1, "token": res, "user": usr,
                                    "nick": rec.get("nick", ""), "avatar": rec.get("avatar", ""),
                                    "admin": 1 if rec.get("admin") else 0})
                    else:
                        self._json({"ok": 0, "error": res})
            elif u.path == "/api/auth/reset_pw":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                ok, res = auth_reset_pw(str(body.get("email", "")), str(body.get("code", "")), str(body.get("pw", "")))
                self._json({"ok": 1, "user": res} if ok else {"ok": 0, "error": res})
            elif u.path == "/api/profile":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                usr = auth_user(str(body.get("token", "")))
                if not usr:
                    self._json({"ok": 0, "error": "auth"})
                else:
                    nick = str(body.get("nick", "")).strip()[:20]
                    bday = str(body.get("birthday", "")).strip()
                    if bday and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", bday):
                        self._json({"ok": 0, "error": "bad_birthday"})
                    else:
                        with _users_lock:
                            rec = USERDB["users"].get(usr)
                            if rec is None:
                                self._json({"ok": 0, "error": "auth"})
                            else:
                                rec["nick"] = nick
                                rec["birthday"] = bday
                                _save_users()
                        self._json({"ok": 1, "nick": nick, "birthday": bday})
            elif u.path == "/api/auth/avatar":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                usr = auth_user(str(body.get("token", "")))
                if not usr:
                    self._json({"ok": 0, "error": "auth"})
                else:
                    url = _save_avatar(usr, str(body.get("avatar", "")))
                    if not url:
                        self._json({"ok": 0, "error": "bad_avatar"})
                    else:
                        with _users_lock:
                            USERDB["users"][usr]["avatar"] = url
                            _save_users()
                        self._json({"ok": 1, "avatar": url})
            elif u.path == "/api/watch/save":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                usr = auth_user(str(body.get("token", "")))
                if not usr:
                    self._json({"ok": 0, "error": "auth"})
                else:
                    items = [str(x) for x in (body.get("items") or []) if str(x).strip()][:200]
                    with _users_lock:
                        USERDB["users"][usr]["watch"] = items
                        _save_users()
                    self._json({"ok": 1})
            elif u.path == "/api/records/save":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                usr = auth_user(str(body.get("token", "")))
                if not usr:
                    self._json({"ok": 0, "error": "auth"})
                else:
                    rec = _arc_rec_clean(body.get("rec"))
                    if not rec:
                        self._json({"ok": 0, "error": "bad_rec"})
                    else:
                        with _users_lock:
                            lst = USERDB["users"][usr].setdefault("records", [])
                            lst.insert(0, rec)
                            del lst[100:]
                            _save_users()
                        self._json({"ok": 1})
            elif u.path == "/api/records/del":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                usr = auth_user(str(body.get("token", "")))
                if not usr:
                    self._json({"ok": 0, "error": "auth"})
                else:
                    try:
                        ts = int(float(body.get("ts", 0) or 0))
                    except Exception:
                        ts = -1
                    with _users_lock:
                        lst = USERDB["users"][usr].get("records", [])
                        before = len(lst)
                        lst[:] = [r for r in lst if int(r.get("ts") or 0) != ts]
                        if len(lst) != before:
                            _save_users()
                    self._json({"ok": 1})
            elif u.path == "/api/lottery/draw":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                usr = auth_user(str(body.get("token", "")))
                if not usr:
                    self._json({"ok": 0, "error": "auth"})
                else:
                    ok, res = _lot_draw(usr)
                    self._json(dict(res, ok=1) if ok else {"ok": 0, "error": res})
            elif u.path.startswith("/api/admin/"):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                me = _is_admin(str(body.get("token", "")))
                if not me:
                    self._json({"ok": 0, "error": "auth"})
                elif u.path == "/api/admin/user_add":
                    un = str(body.get("user", "")).strip()
                    pw = str(body.get("pw", ""))
                    email = str(body.get("email", "")).strip().lower()
                    nick = str(body.get("nick", "")).strip()[:20]
                    if not _valid_name(un):
                        self._json({"ok": 0, "error": "bad_name"})
                    elif not (isinstance(pw, str) and 6 <= len(pw) <= 64):
                        self._json({"ok": 0, "error": "bad_pw"})
                    elif email and not EMAIL_RE.fullmatch(email):
                        self._json({"ok": 0, "error": "bad_email"})
                    else:
                        with _users_lock:
                            if un in USERDB["users"]:
                                self._json({"ok": 0, "error": "used"})
                            else:
                                salt = secrets.token_hex(8)
                                USERDB["users"][un] = {"salt": salt, "hash": _pw_hash(pw, salt), "email": email,
                                                       "nick": nick, "avatar": "", "admin": bool(body.get("admin")),
                                                       "created": time.strftime("%Y-%m-%d %H:%M:%S")}
                                _save_users()
                                self._json({"ok": 1})
                elif u.path == "/api/admin/user_update":
                    un = str(body.get("user", ""))
                    pw = str(body.get("pw", ""))
                    email = str(body.get("email", "")).strip().lower() if "email" in body else None
                    if email is not None and email and not EMAIL_RE.fullmatch(email):
                        self._json({"ok": 0, "error": "bad_email"})
                    elif pw and not (6 <= len(pw) <= 64):
                        self._json({"ok": 0, "error": "bad_pw"})
                    else:
                        with _users_lock:
                            rec = USERDB["users"].get(un)
                            if rec is None:
                                self._json({"ok": 0, "error": "no_user"})
                            else:
                                if "nick" in body:
                                    rec["nick"] = str(body.get("nick", "")).strip()[:20]
                                if email is not None:
                                    rec["email"] = email
                                if "admin" in body:
                                    rec["admin"] = bool(body.get("admin"))
                                if pw:
                                    rec["salt"] = secrets.token_hex(8)
                                    rec["hash"] = _pw_hash(pw, rec["salt"])
                                _save_users()
                                self._json({"ok": 1})
                elif u.path == "/api/admin/user_del":
                    un = str(body.get("user", ""))
                    if un == me:
                        self._json({"ok": 0, "error": "self"})
                    else:
                        with _users_lock:
                            if un not in USERDB["users"]:
                                self._json({"ok": 0, "error": "no_user"})
                            else:
                                USERDB["users"].pop(un, None)
                                for t in [t for t, u2 in USERDB["tokens"].items() if u2 == un]:
                                    USERDB["tokens"].pop(t, None)
                                _save_users()
                                self._json({"ok": 1})
                elif u.path == "/api/admin/user_tokens":
                    un = str(body.get("user", ""))
                    with _users_lock:
                        n2 = 0
                        for t in [t for t, u2 in USERDB["tokens"].items() if u2 == un]:
                            USERDB["tokens"].pop(t, None); n2 += 1
                        _save_users()
                        self._json({"ok": 1, "revoked": n2})
                elif u.path == "/api/admin/lottery":
                    op = str(body.get("op", "cfg"))
                    if op == "clear":
                        with _lot_lock:
                            LOTDB["periods"] = {}
                            _lot_save()
                        self._json({"ok": 1})
                    else:
                        c = LOTDB["cfg"]
                        cyc = str(body.get("cycle", c.get("cycle", "weekly")))
                        if cyc not in ("daily", "weekly", "fixed", "none"):
                            cyc = "weekly"
                        fs = str(body.get("fixed_start", "") or "").strip().replace("T", " ")[:16]
                        fe = str(body.get("fixed_end", "") or "").strip().replace("T", " ")[:16]
                        if cyc == "fixed":
                            st, en = _lot_parse_dt(fs), _lot_parse_dt(fe)
                            if not st or not en or st >= en:
                                self._json({"ok": 0, "error": "bad_period"})
                                return
                        try:
                            lim = max(1, min(100, int(body.get("limit", c.get("limit", 1)))))
                        except Exception:
                            lim = 1
                        with _lot_lock:
                            c["enabled"] = 1 if body.get("enabled") else 0
                            c["cycle"] = cyc
                            c["fixed_start"] = fs if cyc == "fixed" else ""
                            c["fixed_end"] = fe if cyc == "fixed" else ""
                            c["limit"] = lim
                            if "prizes" in body:
                                c["prizes"] = _lot_cfg_clean(body.get("prizes"))
                            _lot_save()
                            self._json({"ok": 1, "cfg": json.loads(json.dumps(c))})
                elif u.path == "/api/admin/site":
                    with _site_lock:
                        if "notice" in body:
                            SITE["notice"] = str(body.get("notice", ""))[:600]
                        if "notice_on" in body:
                            SITE["notice_on"] = 1 if body.get("notice_on") else 0
                        if "qq" in body:
                            qq = re.sub(r"[^0-9A-Za-z\-]", "", str(body.get("qq", "")))[:24]
                            SITE["qq"] = qq or SITE_DEFAULT["qq"]
                        if "qq_hint" in body:
                            hint = str(body.get("qq_hint", ""))[:80]
                            SITE["qq_hint"] = hint or SITE_DEFAULT["qq_hint"]
                        if isinstance(body.get("theme"), dict):
                            th = {}
                            for kk in THEME_KEYS:
                                vv = str(body["theme"].get(kk, "") or "").strip()
                                if re.match(r"^#[0-9a-fA-F]{6}$", vv):
                                    th[kk] = vv.lower()
                            SITE["theme"] = th
                        if isinstance(body.get("modules"), dict):
                            SITE["modules"] = {kk: (1 if body["modules"].get(kk) else 0) for kk in MODULE_KEYS}
                        if isinstance(body.get("texts"), dict):
                            tx = {}
                            for kk, vv in body["texts"].items():
                                kk = str(kk)[:40]
                                vv = str(vv)
                                if kk and vv.strip():
                                    tx[kk] = vv[:300]
                            SITE["texts"] = tx
                        _save_site()
                        self._json({"ok": 1, "site": dict(SITE)})
                elif u.path == "/api/admin/reload":
                    w = str(body.get("what", "all"))
                    if w in ("idx", "all"):
                        def _do_idx():
                            global IDX
                            t0 = time.time()
                            IDX = Index(IDX.path)
                            log("admin reload idx: %.1fs rows=%d" % (time.time() - t0, IDX.total_rows))
                        threading.Thread(target=_do_idx, daemon=True).start()
                        self._json({"ok": 1, "msg": "價格索引已在背景重建, 約需數秒~數十秒"})
                    else:
                        if w in ("ql", "all"):
                            with _QL_LOCK:
                                _QL_CACHE.clear()
                        if w in ("fb", "all"):
                            _fb["cache"].clear(); _fb["neg"].clear(); _fb["inflight"].clear()
                            _fb["glob"] = 0.0
                        if w in ("jina", "all"):
                            with _jina_lock:
                                _jina_cache["mtime"] = -1.0
                        self._json({"ok": 1})
                elif u.path == "/api/admin/smtp":
                    cfg = _smtp_cfg()
                    cfg["host"] = str(body.get("host", "")).strip()[:100]
                    try:
                        cfg["port"] = int(body.get("port") or 465)
                    except Exception:
                        cfg["port"] = 465
                    cfg["user"] = str(body.get("user", "")).strip()[:100]
                    cfg["pass"] = str(body.get("pass", ""))[:200]
                    try:
                        tmp = SMTP_PATH + ".tmp"
                        json.dump(cfg, open(tmp, "w", encoding="utf-8"))
                        os.replace(tmp, SMTP_PATH)
                        self._json({"ok": 1})
                    except Exception as e:
                        self._json({"ok": 0, "error": str(e)})
                elif u.path == "/api/admin/smtp_test":
                    to = str(body.get("to", "")).strip().lower()
                    if not EMAIL_RE.fullmatch(to):
                        self._json({"ok": 0, "error": "bad_email"})
                    else:
                        try:
                            _send_mail(to, "Aion2trade 管理后台測試郵件",
                                       "這是一封測試郵件。\n\nSMTP 配置正常!\n\n-- Aion2trade 管理后台 " + time.strftime("%Y-%m-%d %H:%M:%S"))
                            self._json({"ok": 1})
                        except Exception as e:
                            self._json({"ok": 0, "error": "%s: %s" % (type(e).__name__, e)})
                elif u.path == "/api/admin/ad_save":
                    aid = str(body.get("id", ""))[:20]
                    atype = str(body.get("type", ""))
                    apos = str(body.get("pos", "top"))
                    title = str(body.get("title", "")).strip()[:60]
                    aurl = str(body.get("url", "")).strip()[:500]
                    media_in = body.get("media")   # None=不改; ""=無媒體; dataURL=新上傳
                    enabled = 1 if body.get("enabled", True) else 0
                    if atype not in AD_TYPES:
                        self._json({"ok": 0, "error": "bad_type"})
                    elif apos not in AD_POS:
                        self._json({"ok": 0, "error": "bad_pos"})
                    elif aurl and not re.match(r"^https?://\S+$", aurl):
                        self._json({"ok": 0, "error": "bad_url"})
                    else:
                        with _ads_lock:
                            rec = next((x for x in ADS if x["id"] == aid), None) if aid else None
                            has_new = isinstance(media_in, str) and media_in.startswith("data:")
                            err = ""
                            if aid and not rec:
                                err = "not_found"
                            elif atype == "video" and not rec and not has_new:
                                err = "need_video"
                            new_media = ""
                            if not err and has_new:
                                kind = "video" if media_in.startswith("data:video/") else "image"
                                new_media = _save_ad_media(kind, media_in)
                                if not new_media:
                                    err = "bad_media"
                            if err:
                                self._json({"ok": 0, "error": err})
                            else:
                                if rec:
                                    if new_media and rec["media"] and rec["media"] != new_media:
                                        _ad_del_media(rec["media"])
                                    rec.update({"type": atype, "pos": apos, "title": title,
                                                "url": aurl, "enabled": enabled})
                                    if new_media:
                                        rec["media"] = new_media
                                else:
                                    rec = {"id": secrets.token_hex(6), "type": atype, "pos": apos,
                                           "title": title, "url": aurl, "media": new_media,
                                           "enabled": enabled,
                                           "created": time.strftime("%Y-%m-%d %H:%M:%S")}
                                    ADS.append(rec)
                                _save_ads()
                                self._json({"ok": 1, "id": rec["id"], "ads": ADS})
                elif u.path == "/api/admin/ad_del":
                    aid = str(body.get("id", ""))
                    with _ads_lock:
                        rec = next((x for x in ADS if x["id"] == aid), None)
                        if not rec:
                            self._json({"ok": 0, "error": "not_found"})
                        else:
                            ADS.remove(rec)
                            _ad_del_media(rec["media"])
                            _save_ads()
                            self._json({"ok": 1, "ads": ADS})
                elif u.path == "/api/admin/ad_move":
                    aid = str(body.get("id", ""))
                    d = 1 if str(body.get("dir", "")) in ("down", "1") else -1
                    with _ads_lock:
                        i = next((k for k, x in enumerate(ADS) if x["id"] == aid), -1)
                        j = i + d
                        if i < 0 or j < 0 or j >= len(ADS):
                            self._json({"ok": 0, "error": "bad_move"})
                        else:
                            ADS[i], ADS[j] = ADS[j], ADS[i]
                            _save_ads()
                            self._json({"ok": 1, "ads": ADS})
                elif u.path == "/api/admin/ad_toggle":
                    aid = str(body.get("id", ""))
                    on = 1 if body.get("on", True) else 0
                    with _ads_lock:
                        rec = next((x for x in ADS if x["id"] == aid), None)
                        if not rec:
                            self._json({"ok": 0, "error": "not_found"})
                        else:
                            rec["enabled"] = on
                            _save_ads()
                            self._json({"ok": 1, "ads": ADS})
                elif u.path == "/api/admin/cs/reply":
                    key = str(body.get("key", ""))
                    with _cs_lock:
                        conv = CS.get(key)
                    if not conv:
                        self._json({"ok": 0, "error": "not_found"})
                    elif not cs_post(key, "", "a", body.get("text")):
                        self._json({"ok": 0, "error": "empty"})
                    else:
                        with _cs_lock:
                            CS[key]["ua"] = 0    # 管理員已讀
                        self._json({"ok": 1})
                elif u.path == "/api/admin/restart":
                    svc = str(body.get("svc", ""))
                    if svc not in ("th-dashboard", "th-live"):
                        self._json({"ok": 0, "error": "bad_svc"})
                    else:
                        def _do_restart():
                            try:
                                subprocess.run(["systemctl", "restart", svc], capture_output=True, timeout=60)
                            except Exception as e:
                                log("restart %s fail: %r" % (svc, e))
                        threading.Timer(0.5, _do_restart).start()
                        self._json({"ok": 1, "msg": "正在重啟 %s, 幾秒後自動恢復" % svc})
                elif u.path == "/api/admin/netmode":
                    m = str(body.get("mode", ""))
                    link = str(body.get("link", "both"))
                    if m not in ("auto", "direct", "proxy") or link not in ("price", "sales", "both"):
                        self._json({"ok": 0, "error": "bad_mode"})
                    else:
                        try:
                            d = json.load(open(NET_CTRL_PATH, encoding="utf-8"))
                            if not isinstance(d, dict):
                                d = {}
                        except Exception:
                            d = {}
                        for k in (("price", "sales") if link == "both" else (link,)):
                            d[k] = m
                        d["ts"] = time.time()
                        tmp = NET_CTRL_PATH + ".tmp"
                        with open(tmp, "w", encoding="utf-8") as f:
                            json.dump(d, f)
                        os.replace(tmp, NET_CTRL_PATH)
                        self._json({"ok": 1, "mode": m, "link": link, "ctrl": _net_ctrl()})
                elif u.path == "/api/admin/nettest":
                    link = str(body.get("link", "") or "") or None
                    via = str(body.get("via", "") or "") or None
                    if link not in (None, "price", "sales") or via not in (None, "direct", "proxy"):
                        self._json({"ok": 0, "error": "bad_link"})
                    else:
                        self._json(dict({"ok": 1}, **_admin_nettest(link, via)))
                else:
                    self._send(404, "text/plain; charset=utf-8", "not found".encode())
            else:
                self._send(404, "text/plain; charset=utf-8", "not found".encode())
        except BrokenPipeError:
            pass
        except Exception as e:
            try:
                self._json({"error": f"{type(e).__name__}: {e}"})
            except Exception:
                pass

    def do_GET(self):
        if not self._rl_gate():
            return
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        try:
            _xff = self.headers.get("X-Forwarded-For", "")
            heartbeat(_xff.split(",")[0].strip() if _xff else self.client_address[0])
            if u.path == "/":
                xff = self.headers.get("X-Forwarded-For", "")
                ip = (xff.split(",")[0].strip() if xff else self.client_address[0])
                visit_count(ip)
                # 首頁渲染時簽發工作階段 token, 供 /api/data/* 驗證 (前端 window.__DT)
                _html = open(os.path.join(WS, "th_dashboard.html"), "rb").read()
                _html = _html.replace(b"__DATA_TOKEN__", _dt_issue().encode())
                self._send(200, "text/html; charset=utf-8", _html)
            elif u.path == "/widget":
                # 桌面浮窗版 (Tauri) 專用輕量頁: 登入閘 + 行情監控, 每次請求現讀磁碟
                _w = open(os.path.join(WS, "th_widget.html"), "rb").read()
                # 簽發資料 token, 供浮窗內建打造計算機讀 /api/data/* (前端 window.__DT)
                _w = _w.replace(b"__DATA_TOKEN__", _dt_issue().encode())
                self._send(200, "text/html; charset=utf-8", _w)
            elif u.path == "/opttest":
                _w = open(os.path.join(WS, "opttest.html"), "rb").read()
                self._send(200, "text/html; charset=utf-8", _w)
            elif u.path == "/api/visits":
                with _visits_lock:
                    base = {"ok": 1, "pv": VISITS["pv"], "uv": len(VISITS["ips"]), "online": len(ONLINE)}
                try:
                    st = json.load(open(os.path.join(DST, "live_status.json"), encoding="utf-8"))
                    # 心跳超过300秒视为抓取程序失联 (抓取每小时一轮, 心跳每60秒滴答, 留足大文件同步余量)
                    base["feed"] = 1 if (st.get("ok") and time.time() - float(st.get("hb", 0)) < 300) else 0
                    base["feed_err"] = "" if base["feed"] else (st.get("err") or "抓取程序无响应")
                except Exception:
                    base["feed"] = 0
                    base["feed_err"] = "抓取程序无响应"
                # 挂单通道状态: 探测/点击成功过且之后没失败 = 在线 (探测每30分钟一次, 失败立即转红)
                _snow = time.time()
                base["sales"] = 1 if (_fb.get("st_ok") and not _fb.get("st_bad")
                                      and _snow >= _fb.get("glob", 0)) else 0
                base["sales_info"] = (("最後成功 %s · %s" % (time.strftime("%H:%M", time.localtime(_fb.get("st_ok", 0))), _fb.get("st_via", "?")))
                                      if base["sales"] else (_fb.get("st_err") or "等待首次探测"))
                self._json(base)
            elif u.path == "/api/jina":
                d = api_jina()
                self._json(d if d else {"ok": 0, "error": "no data"})
            elif u.path == "/api/jina_index":
                self._json(api_jina_index())
            elif u.path == "/api/jina_hist":
                try:
                    hist = json.load(open(JINA_HIST_PATH, encoding="utf-8"))
                    if not isinstance(hist, list):
                        hist = []
                except Exception:
                    hist = []
                self._json({"ok": 1, "hist": hist[-1500:]})
            elif u.path == "/echarts.min.js":
                self._send(200, "application/javascript; charset=utf-8", open(os.path.join(WS, "echarts.min.js"), "rb").read())
            elif u.path == "/ads.txt":
                try:
                    _at = open(os.path.join(WS, "ads.txt"), "rb").read()
                except OSError:
                    _at = b"google.com, pub-3747733934885204, DIRECT, f08c47fec0942fa0\n"
                self._send(200, "text/plain; charset=utf-8", _at)
            elif u.path in ("/manifest.webmanifest", "/manifest.json"):
                _mf = json.dumps({
                    "name": "Aion2 交易行行情",
                    "short_name": "Aion2行情",
                    "start_url": "/",
                    "display": "standalone",
                    "background_color": "#0b1020",
                    "theme_color": "#0b1020",
                    "icons": [{"src": "/logo_icon.png", "sizes": "512x512", "type": "image/png", "purpose": "any"}]
                }, ensure_ascii=False).encode("utf-8")
                self._send(200, "application/manifest+json; charset=utf-8", _mf)
            elif u.path == "/_setauth.html":
                try:
                    _d = open(os.path.join(WS, "_setauth.html"), "rb").read()
                except OSError:
                    _d = b"no file"
                self._send(200, "text/html; charset=utf-8", _d)
            elif u.path in ("/logo_full.png", "/logo_icon.png", "/favicon.png", "/logo_wordmark.png", "/logo_login.png"):
                try:
                    _d = open(os.path.join(WS, u.path.lstrip("/")), "rb").read()
                except OSError:
                    self._send(404, "text/plain; charset=utf-8", b"no logo")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(_d)))
                self.send_header("Cache-Control", "public, max-age=86400")
                self.end_headers()
                self.wfile.write(_d)
            elif u.path == "/api/meta":
                self._json(IDX.meta())
            elif u.path == "/api/data/token":
                # 浮窗等頁面取新的資料 token (30分鐘有效); 來源檢查同 /api/data/*
                _host = (self.headers.get("Host") or "").split(":")[0]
                _src_ok = True
                for _hk in ("Origin", "Referer"):
                    _hv = self.headers.get(_hk) or ""
                    if _hv:
                        _sh = urllib.parse.urlparse(_hv).hostname
                        if _sh and _host and _sh != _host:
                            _src_ok = False
                if not _src_ok:
                    self._send(403, "text/plain; charset=utf-8", "403 cross-origin".encode("utf-8"))
                else:
                    self._json({"ok": 1, "t": _dt_issue()})
            elif u.path == "/api/data/craft" or u.path == "/api/data/inherit":
                # 拆出的配方/命名資料 (原 HTML 內嵌塊)。兩層防護:
                # L1 來源: 有帶 Origin/Referer 時必須同域 (裸 curl 兩個都沒有, 靠 L2 擋)
                # L2 token: 首頁簽發的工作階段 token, X-Data-Token 標頭或 ?t= 參數
                _host = (self.headers.get("Host") or "").split(":")[0]
                _src_ok = True
                for _hk in ("Origin", "Referer"):
                    _hv = self.headers.get(_hk) or ""
                    if _hv:
                        _sh = urllib.parse.urlparse(_hv).hostname
                        if _sh and _host and _sh != _host:
                            _src_ok = False
                _tok = self.headers.get("X-Data-Token") or (q.get("t") or [""])[0]
                if not _src_ok:
                    self._send(403, "text/plain; charset=utf-8", "403 cross-origin".encode("utf-8"))
                elif not _dt_ok(_tok):
                    self._send(401, "text/plain; charset=utf-8", "401 need data token (open homepage first)".encode("utf-8"))
                else:
                    _d = DATA_CRAFT if u.path == "/api/data/craft" else DATA_INHERIT
                    if _d is None:
                        self._send(500, "application/json; charset=utf-8",
                                   b'{"ok":0,"error":"data file missing"}')
                    else:
                        self._json(_d)
            elif u.path == "/api/indices":
                self._json(IDX.indices())
            elif u.path == "/api/craft":
                keys = [x for x in (q.get("keys") or [""])[0].split(",") if x][:80]
                raw = (q.get("sid") or [""])[0]
                sids = [x for x in raw.split(",") if x.strip().lstrip("-").isdigit()][:80]
                self._json({"ok": 1, "prices": IDX.craft(keys, sids)})
            elif u.path == "/api/watch":
                global WATCH
                add = (q.get("add") or [""])[0]
                dele = (q.get("del") or [""])[0]
                with _watch_lock:
                    if add and add not in WATCH:
                        WATCH.append(add)
                    if dele and dele in WATCH:
                        WATCH.remove(dele)
                    try:
                        json.dump(WATCH, open(WATCH_PATH, "w", encoding="utf-8"))
                    except Exception:
                        pass
                self._json({"ok": 1, "watch": watch_info()})
            elif u.path == "/api/watch/get":
                usr = auth_user((q.get("token") or [""])[0])
                if not usr:
                    self._json({"ok": 0, "error": "auth"})
                else:
                    w = USERDB["users"].get(usr, {}).get("watch")
                    self._json({"ok": 1, "items": [str(x) for x in w] if isinstance(w, list) else None})
            elif u.path == "/api/records/get":
                usr = auth_user((q.get("token") or [""])[0])
                if not usr:
                    self._json({"ok": 0, "error": "auth"})
                else:
                    lst = USERDB["users"].get(usr, {}).get("records")
                    self._json({"ok": 1, "records": lst if isinstance(lst, list) else []})
            elif u.path == "/api/indexseries":
                self._json(IDX.index_series(
                    int(q.get("server", ["70"])[0]),
                    q.get("tag", ["__ALL__"])[0],
                    float(q.get("hours", ["24"])[0]),
                    int(q.get("bucket", ["300"])[0])))
            elif u.path == "/api/series":
                key = q.get("key", [""])[0]
                sid = int(q.get("server", ["70"])[0])
                hours = float(q.get("hours", ["24"])[0])
                bucket = int(q.get("bucket", ["0"])[0])
                pts = IDX.series(key, sid, hours)
                if bucket >= 60 and pts:
                    if hours and hours * 3600 / bucket > 4000:  # 點數太多 -> 自動粗粒度
                        bucket = int(hours * 3600 / 4000) + 1
                    out, cur_sum, cur_n, last_c = [], 0.0, 0, 0
                    t = (int(pts[0][0]) // bucket + 1) * bucket
                    for ts, p, cnt in pts:
                        while t <= ts:
                            if cur_n: out.append([t, round(cur_sum / cur_n), last_c])
                            cur_sum, cur_n = 0.0, 0
                            t += bucket
                        cur_sum += p; cur_n += 1; last_c = cnt
                    if cur_n: out.append([t, round(cur_sum / cur_n), last_c])
                    pts = out
                self._json(pts)
            elif u.path.startswith("/ads/"):
                fn = urllib.parse.unquote(u.path[5:])
                ext = fn.rsplit(".", 1)[-1].lower() if "." in fn else ""
                if not fn or "/" in fn or ".." in fn or ext not in AD_IMG_EXT + AD_VID_EXT:
                    self._send(404, "text/plain; charset=utf-8", b"no ad media")
                    return
                fp = os.path.join(ADS_DIR, fn)
                if not os.path.isfile(fp):
                    self._send(404, "text/plain; charset=utf-8", b"no ad media")
                    return
                size = os.path.getsize(fp)
                ctype = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp", "gif": "image/gif",
                         "mp4": "video/mp4", "webm": "video/webm"}[ext]
                rng = (self.headers.get("Range") or "").strip()
                m = re.fullmatch(r"bytes=(\d+)-(\d*)", rng) if rng.startswith("bytes=") else None
                try:
                    if m:   # 影片拖動進度條需要 Range (206)
                        a = int(m.group(1))
                        b = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
                        if a > b or a >= size:
                            self.send_response(416)
                            self.send_header("Content-Range", "bytes */%d" % size)
                            self.send_header("Content-Length", "0")
                            self.end_headers()
                            return
                        with open(fp, "rb") as f:
                            f.seek(a)
                            data = f.read(b - a + 1)
                        self.send_response(206)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Range", "bytes %d-%d/%d" % (a, b, size))
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Accept-Ranges", "bytes")
                        self.send_header("Cache-Control", "public, max-age=86400")
                        self.end_headers()
                        self.wfile.write(data)
                    else:
                        self.send_response(200)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Content-Length", str(size))
                        self.send_header("Accept-Ranges", "bytes")
                        self.send_header("Cache-Control", "public, max-age=86400")
                        self.end_headers()
                        with open(fp, "rb") as f:
                            shutil.copyfileobj(f, self.wfile, 256 * 1024)
                except BrokenPipeError:
                    pass
            elif u.path.startswith("/avatar/"):
                fn = urllib.parse.unquote(u.path[8:])
                ext = fn.rsplit(".", 1)[-1].lower() if "." in fn else ""
                if not fn or "/" in fn or ".." in fn or ext not in ("jpg", "png", "webp"):
                    self._send(404, "text/plain; charset=utf-8", b"no avatar")
                    return
                try:
                    _d = open(os.path.join(AVATAR_DIR, fn), "rb").read()
                except OSError:
                    self._send(404, "text/plain; charset=utf-8", b"no avatar")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/" + ("jpeg" if ext == "jpg" else ext))
                self.send_header("Content-Length", str(len(_d)))
                self.send_header("Cache-Control", "public, max-age=600")
                self.end_headers()
                self.wfile.write(_d)
            elif u.path == "/api/auth/me":
                usr = auth_user((q.get("token") or [""])[0])
                if usr:
                    with _users_lock:
                        rec = USERDB["users"].get(usr) or {}
                    self._json({"user": usr, "nick": rec.get("nick", ""), "avatar": rec.get("avatar", ""),
                                "birthday": rec.get("birthday", ""), "email": rec.get("email", ""),
                                "admin": 1 if rec.get("admin") else 0})
                else:
                    self._json({"user": None})
            elif u.path == "/api/auth/_peek" and os.environ.get("TH_DEBUG") == "1":
                if (q.get("k") or [""])[0] != "avdebug":
                    self._json({"ok": 0})
                else:
                    em = (q.get("email") or [""])[0].strip().lower()
                    rec = EMAIL_CODES.get(em)
                    self._json({"ok": 1, "code": rec[0] if rec else None})
            elif u.path == "/api/sales":
                self._json(api_sales(q.get("key", [""])[0], q.get("server", ["70"])[0]))
            elif u.path == "/api/ql":
                ent = ql_listings(q.get("server", ["70"])[0])
                self._json(ent if ent else {"qid": 0, "items": {}})
            elif u.path.startswith("/icon/"):
                self._icon(u.path[6:])
            elif u.path == "/robots.txt":
                # 對善意爬蟲表明態度: 頁面可收錄, API 資料別扒
                self._send(200, "text/plain; charset=utf-8",
                           b"User-agent: *\nAllow: /\nDisallow: /api/\n"
                           b"Sitemap: https://aion2trade.asia/sitemap.xml\n")
            elif u.path == "/rank" or u.path == "/guide" or u.path == "/item" or u.path.startswith("/item/"):
                _st, _bd = _ssr_route(u, q)
                self.send_response(_st)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(_bd)))
                self.send_header("Cache-Control", "public, max-age=120")
                self.end_headers()
                self.wfile.write(_bd)
            elif u.path == "/sitemap.xml":
                # 2026-12-24: SEO 收錄入口; 2026-12-25: 加 lastmod; 2026-12-26: 動態收錄全部二級頁/物品頁
                self._send(200, "application/xml; charset=utf-8", _sitemap_xml())
            elif u.path == "/favicon.ico":
                self._send(200, "image/x-icon", b"")
            elif u.path == "/admin":
                _a = open(os.path.join(WS, "th_admin.html"), "rb").read()
                self._send(200, "text/html; charset=utf-8", _a)
            elif u.path == "/api/site":
                with _site_lock:
                    self._json(dict(SITE))
            elif u.path == "/api/lottery/status":
                self._json(_lot_status(auth_user((q.get("token") or [""])[0])))
            elif u.path == "/api/ads":
                with _ads_lock:
                    self._json({"ok": 1, "ads": [{k: x[k] for k in ("id", "type", "pos", "title", "url", "media")}
                                                 for x in ADS if x["enabled"]]})
            elif u.path == "/api/tips":
                self._json(_tips_data())
            elif u.path == "/api/cs/poll":
                key, _n, ok = cs_key((q.get("token") or [""])[0], (q.get("vid") or [""])[0])
                if not ok:
                    self._json({"ok": 0, "error": "bad_vid"})
                else:
                    try:
                        after = float((q.get("after") or ["0"])[0])
                    except Exception:
                        after = 0
                    self._json(cs_poll(key, after))
            elif u.path.startswith("/api/admin/"):
                if not _is_admin((q.get("token") or [""])[0]):
                    self._json({"ok": 0, "error": "auth"})
                elif u.path == "/api/admin/overview":
                    self._json(_admin_overview())
                elif u.path == "/api/admin/users":
                    self._json({"ok": 1, "users": _admin_users()})
                elif u.path == "/api/admin/lottery":
                    self._json(_admin_lottery())
                elif u.path == "/api/admin/ads":
                    with _ads_lock:
                        self._json({"ok": 1, "ads": [dict(x) for x in ADS]})
                elif u.path == "/api/admin/files":
                    self._json({"ok": 1, "files": _admin_files()})
                elif u.path == "/api/admin/loglist":
                    self._json({"ok": 1, "logs": [{k: v for k, v in x.items() if k != "path"} for x in _log_files()]})
                elif u.path == "/api/admin/cs":
                    with _cs_lock:
                        lst = []
                        for k, c in CS.items():
                            ms = c.get("msgs") or []
                            last = ms[-1] if ms else None
                            lst.append({"key": k, "name": c.get("name", ""),
                                        "n": len(ms), "ua": c.get("ua", 0),
                                        "last": (last or {}).get("t", "")[:60],
                                        "lf": (last or {}).get("f", ""),
                                        "ts": (last or {}).get("ts", 0)})
                    lst.sort(key=lambda x: -x["ts"])
                    self._json({"ok": 1, "convs": lst})
                elif u.path == "/api/admin/cs_msgs":
                    key = (q.get("key") or [""])[0]
                    try:
                        after = float((q.get("after") or ["0"])[0])
                    except Exception:
                        after = 0
                    with _cs_lock:
                        conv = CS.get(key)
                        if not conv:
                            self._json({"ok": 1, "msgs": []})
                        else:
                            ms = conv["msgs"]
                            out = ms[-50:] if after <= 0 else [m for m in ms if m["ts"] > after][-200:]
                            self._json({"ok": 1, "name": conv.get("name", ""), "msgs": out})
                elif u.path == "/api/admin/logs":
                    name = (q.get("name") or [""])[0]
                    try:
                        n = min(max(int((q.get("n") or ["200"])[0]), 10), 2000)
                    except Exception:
                        n = 200
                    fp = next((x["path"] for x in _log_files() if x["name"] == name), None)
                    if not fp:
                        self._json({"ok": 0, "error": "bad_log"})
                    else:
                        self._json({"ok": 1, "lines": _tail_lines(fp, n)})
                elif u.path == "/api/admin/smtp":
                    cfg = _smtp_cfg()
                    self._json({"ok": 1, "cfg": {k: str(cfg.get(k, "")) for k in ("host", "port", "user", "pass")}})
                else:
                    self._send(404, "text/plain; charset=utf-8", "not found".encode())
            else:
                self._send(404, "text/plain; charset=utf-8", "not found".encode())
        except BrokenPipeError:
            pass
        except Exception as e:
            try:
                self._json({"error": f"{type(e).__name__}: {e}"})
            except Exception:
                pass

if __name__ == "__main__":
    log(f"索引已載入: {IDX.total_rows} 行, 最新 {IDX.last_ts or '(無)'}")
    _bind = os.environ.get("TH_BIND", "0.0.0.0")   # 架好反向代理後可設 TH_BIND=127.0.0.1 關閉對外直連
    srv = ThreadingHTTPServer((_bind, PORT), H)
    if "--no-open" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}/")).start()
    log(f"儀表板: http://127.0.0.1:{PORT}/   (Ctrl+C 關閉)")
    threading.Thread(target=_fb_probe_loop, daemon=True).start()
    srv.serve_forever()