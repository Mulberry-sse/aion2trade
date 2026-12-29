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

# ── 站內通知 (notify.json: 管理員發送, 前台右上角鈴鐺; 最多保留 50 條) ──
NOTIFY_PATH = os.path.join(DST, "notify.json")
_notify_lock = threading.Lock()
def _notify_load():
    try:
        d = json.load(open(NOTIFY_PATH, encoding="utf-8-sig"))
        if isinstance(d, dict) and isinstance(d.get("items"), list):
            return d
    except Exception:
        pass
    return {"items": []}
NOTIFY = _notify_load()
def _notify_save():
    try:
        json.dump(NOTIFY, open(NOTIFY_PATH, "w", encoding="utf-8"))
    except Exception:
        pass
def _notify_list_locked():
    return [dict(x) for x in NOTIFY["items"]]
def _notify_list():
    with _notify_lock:
        return _notify_list_locked()

# SSE 實時推送: 每個在線客戶端一個隊列, 新通知入庫後廣播喚醒
_ntf_streams, _ntf_streams_lock = [], threading.Lock()
def _notify_broadcast():
    with _ntf_streams_lock:
        qs = list(_ntf_streams)
    for q in qs:
        try:
            q.put_nowait(1)
        except Exception:
            pass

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
def _lot_slots(p, n, wt):
    """獎品中獎名額: 庫存>0 = 庫存數(不超過參加人數); -1(不限) 按權重佔比折算; 0 = 不發"""
    try: st = int(p.get("stock", -1))
    except Exception: st = -1
    if st == 0: return 0
    if st > 0: return max(0, min(st, n))
    try: w = max(0, int(p.get("weight", 0)))
    except Exception: w = 0
    if wt <= 0 or n <= 0: return 0
    return int(n * w / wt)
def _lot_join(usr):
    """用戶 usr 參加當前周期抽獎 -> (ok, payload_or_errcode)。每人每期 1 個名額, 周期結束统一開獎"""
    with _lot_lock:
        c = LOTDB["cfg"]
        if not c.get("enabled"):
            return False, "disabled"
        pid, nxt, err = _lot_period()
        if err:
            return False, err
        per = LOTDB["periods"].setdefault(pid, {"total": 0, "used": {}, "joined": {}, "wins": []})
        joined = per.setdefault("joined", {})
        if usr in joined:
            return False, "used"
        joined[usr] = int(time.time())
        per["total"] = int(per.get("total", 0)) + 1
        _lot_save()
        return True, {"period": pid, "next": nxt, "join_n": len(joined)}
def _lot_closeout(pid_now):
    """把有人參加但尚未開獎的歷史周期結算掉 (需在 _lot_lock 內呼叫)。開獎: 庫存=名額, 不限按權重折算, 每人最多中一個"""
    done = False
    for k in sorted(LOTDB["periods"].keys()):
        per = LOTDB["periods"][k]
        if k == pid_now or per.get("drawn"):
            continue
        users = sorted((per.get("joined") or {}).keys())
        n = len(users)
        prizes = LOTDB["cfg"].get("prizes") or []
        wt = sum(max(0, int(p.get("weight", 0))) for p in prizes)
        random.shuffle(users)
        order = list(range(len(prizes)))
        random.shuffle(order)   # 亂序發獎, 避免列表順序偏袒
        winners, won = [], set()
        now = int(time.time())
        for i in order:
            p = prizes[i]
            slots = _lot_slots(p, n, wt)
            for u in users:
                if slots <= 0: break
                if u in won: continue
                won.add(u)
                winners.append({"u": u, "prize": str(p.get("name", ""))[:24],
                                "note": str(p.get("note", ""))[:40], "ts": now})
                slots -= 1
        per["winners"] = winners[-500:]
        per["join_n"] = n
        per["drawn"] = 1
        per["drawn_at"] = now
        done = True
    if done:
        _lot_save()
def _lot_status(usr=None):
    """前台狀態: 獎品+本期參加人數+上期開獎結果+是否已參加 (usr 可選)"""
    with _lot_lock:
        c = LOTDB["cfg"]
        pid, nxt, err = _lot_period()
        _lot_closeout(pid if not err else None)
        prizes, tot_w = [], 0
        for p in (c.get("prizes") or []):
            try: w = max(0, int(p.get("weight", 0)))
            except Exception: w = 0
            try: st = int(p.get("stock", -1))
            except Exception: st = -1
            tot_w += w
            prizes.append({"name": str(p.get("name", ""))[:24], "note": str(p.get("note", ""))[:40],
                           "weight": w, "stock": st})
        cur = LOTDB["periods"].get(pid) or {}
        joined_map = cur.get("joined") or {}
        n_join = len(joined_map)
        # 中獎率 = 名額 ÷ 本期參加人數 (即時估算; 不限庫存獎品即權重佔比)
        for p in prizes:
            slots = _lot_slots(p, n_join, tot_w)
            p["slots"] = slots
            p["pct"] = round(slots * 100.0 / n_join, 2) if n_join > 0 else 0.0
        last = None
        for k in sorted(LOTDB["periods"].keys()):
            per0 = LOTDB["periods"][k]
            if k == pid or not per0.get("drawn"): continue
            ws = per0.get("winners")
            if ws is None: ws = per0.get("wins") or []
            last = {"period": k, "join_n": int(per0.get("join_n", 0) or 0),
                    "drawn_at": int(per0.get("drawn_at", 0) or 0),
                    "winners": [{"u": w.get("u", ""), "prize": w.get("prize", ""),
                                 "note": w.get("note", ""), "ts": w.get("ts", 0)} for w in ws[-20:]]}
        out = {"ok": 1, "enabled": 1 if c.get("enabled") else 0, "cycle": str(c.get("cycle", "weekly")),
               "prizes": prizes, "period": pid, "next": nxt, "error": err,
               "join_n": n_join, "total": int(cur.get("total", 0)), "last": last,
               "logged": 1 if usr else 0}
        if usr:
            out["joined"] = 1 if usr in joined_map else 0
        return out
def _admin_lottery():
    """後台全量: 配置+本期統計+跨期開獎名單 (最新 200 條)"""
    with _lot_lock:
        pid, nxt, err = _lot_period()
        _lot_closeout(pid if not err else None)
        allw, all_total = [], 0
        for k, per in LOTDB["periods"].items():
            all_total += int(per.get("total", 0))
            ws = per.get("winners")
            if ws is None: ws = per.get("wins") or []
            for w in ws:
                allw.append({"u": w.get("u", ""), "prize": w.get("prize", ""),
                             "ts": w.get("ts", 0), "period": k})
        allw.sort(key=lambda x: -int(x.get("ts", 0)))
        per = LOTDB["periods"].get(pid) or {}
        return {"ok": 1, "cfg": json.loads(json.dumps(LOTDB["cfg"])), "period": pid,
                "next": nxt, "error": err, "period_total": int(per.get("total", 0)),
                "join_n": len(per.get("joined") or {}), "all_total": all_total,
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
    try:  # 國際服采集心跳 (th-live-gl; 未部署/未配置時顯示失聯, 属正常過渡狀態)
        st = json.load(open(os.path.join(DST, "live_status_gl.json"), encoding="utf-8"))
        o["feed_gl"] = 1 if (st.get("ok") and now - float(st.get("hb", 0)) < 1500) else 0
        o["feed_gl_hb"] = int(float(st.get("hb", 0)))
        o["feed_gl_err"] = str(st.get("err_msg") or st.get("err") or "")
    except Exception:
        o["feed_gl"] = 0; o["feed_gl_hb"] = 0; o["feed_gl_err"] = "無 live_status_gl.json"
    try:  # 韓服采集心跳 (th-live-kr; 状态文件格式与臺服不同: ts时间戳 + 成功/失败市場數)
        st = json.load(open(os.path.join(DST, "live_status_kr.json"), encoding="utf-8"))
        o["feed_kr"], o["feed_kr_err"] = _feed_of("live_status_kr.json", now, "kr")
        try:
            o["feed_kr_hb"] = int(time.mktime(time.strptime(str(st.get("ts", "")), "%Y-%m-%d %H:%M:%S")))
        except Exception:
            o["feed_kr_hb"] = 0
        o["feed_kr_ok"] = int(st.get("servers_ok") or 0)
        o["feed_kr_fail"] = int(st.get("servers_fail") or 0)
        o["feed_kr_cycle"] = int(st.get("cycle") or 0)
    except Exception:
        o["feed_kr"] = 0; o["feed_kr_hb"] = 0; o["feed_kr_err"] = "無 live_status_kr.json"
        o["feed_kr_ok"] = 0; o["feed_kr_fail"] = 0; o["feed_kr_cycle"] = 0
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
    o["sales_kr"], o["sales_kr_info"] = _sales_of(_krs, now)   # 韓服挂單通道 (獨立token/快取)
    o["sales_t_kr"] = int(_krs.get("st_ok") or 0)
    o["sales_gl"], o["sales_gl_info"] = _sales_of(_gls, now)   # 國際服挂單通道 (獨立token/快取)
    o["sales_t_gl"] = int(_gls.get("st_ok") or 0)
    o["kr_via"] = "proxy" if _krs.get("st_via") == "Clash隧道" else "direct"   # 韓服挂單出口
    o["gl_via"] = "proxy" if _gls.get("st_via") == "Clash隧道" else "direct"   # 國際服挂單出口
    o["net_ctrl"] = _net_ctrl()  # 后台手动网络模式
    with IDX.lock:  # 價格索引
        o["rows"] = IDX.total_rows; o["last_ts"] = IDX.last_ts
        o["items_n"] = len({k for (k, s) in IDX.data})
    with IDX_GL.lock:  # 國際服價格索引 (未采集時為空, 属正常過渡狀態)
        o["rows_gl"] = IDX_GL.total_rows; o["last_ts_gl"] = IDX_GL.last_ts
    for tag, p in (("jina_mtime", JINA_PATH), ("hist_mtime", JINA_HIST_PATH),
                   ("sales_mtime", os.path.join(DST, "sales_latest.csv")),
                   ("csv_mtime", IDX.path), ("csv_size", IDX.path),
                   ("gl_csv_mtime", IDX_GL.path), ("gl_csv_size", IDX_GL.path)):
        try:
            o[tag] = int(os.path.getsize(p)) if tag.endswith("_size") else int(os.path.getmtime(p))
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
    for svc in ("th-dashboard", "th-live", "th-live-kr", "th-live-gl"):  # systemd 服務狀態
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

# ==================== 韓服 (KR) 交易行 — 與台服完全隔離的獨立區塊 ====================
# 數據: th_out/price_history_kr_all.csv (由 th_live_kr.py 采集; 不存在也不報錯)
# 挂單明細: 按需實時抓 NC (與台服 _fb_get 同套路, 但獨立 token/快取/節流, 互不干擾)
# 韓服新區 19-21 正名 (取自基納比價 jina_scrape.SRV_NUM2NAME_EXT)
KR_EXT_M = {19: "法夫尼爾 魔19", 20: "因得納赫 魔20", 21: "伊斯夏爾肯 魔21"}
KR_EXT_T = {19: "伊修特勒 天19", 20: "提亞馬特 天20", 21: "波伊塔 天21"}
KR_REGION_M = {i: (REGION_NAMES.get(i) or KR_EXT_M.get(i) or f"魔{i}") for i in range(1, 22)}
KR_REGION_T = {i: (REGION_NAMES_T.get(i) or KR_EXT_T.get(i) or f"天{i}") for i in range(1, 22)}
KR_SERVERS = [(12019, KR_REGION_M[19] + "區"), (70, "魔族(世界)"), (60, "天族(世界)"),
              (80, "兌換所(天族世界·鑽石)"), (90, "兌換所(魔族世界·鑽石)")]
for _i in range(1, 22):
    if _i != 19:
        KR_SERVERS.append((12000 + _i, KR_REGION_M[_i] + "區"))
for _i in range(1, 22):
    KR_SERVERS.append((11000 + _i, KR_REGION_T[_i] + "區"))
for _i in range(1, 22):
    KR_SERVERS.append((2000 + _i, KR_REGION_M[_i] + "·兌換所"))
for _i in range(1, 22):
    KR_SERVERS.append((1000 + _i, KR_REGION_T[_i] + "·兌換所"))
KR_REGIONS = ([{"n": KR_REGION_M[i], "sid": 12000 + i, "f": "M"} for i in sorted(KR_REGION_M)]
              + [{"n": KR_REGION_T[i], "sid": 11000 + i, "f": "T"} for i in sorted(KR_REGION_T)])
KR_XREGIONS = ([{"n": KR_REGION_M[i], "sid": 2000 + i, "f": "M"} for i in sorted(KR_REGION_M)]
               + [{"n": KR_REGION_T[i], "sid": 1000 + i, "f": "T"} for i in sorted(KR_REGION_T)])
IDX_KR = Index(os.path.join(DST, "price_history_kr_all.csv"))
log("韓服索引: rows=%d last=%s" % (IDX_KR.total_rows, IDX_KR.last_ts or "(無)"))

# ---- 韓服挂單按需抓取 (獨立 token 熱重載 / 快取30分 / 節流1/3s / 出錯全域冷卻) ----
_KRS_TTL, _KRS_NEG_TTL, _KRS_MIN_IV, _KRS_MAXPAGES = 1800, 120, 1.0 / 3.0, 5
_krs = {"cache": {}, "neg": {}, "glob": 0.0, "next": 0.0, "tok": "", "tok_mt": -1.0, "tok_fn": "",
        "st_ok": 0.0, "st_bad": False, "st_err": "", "st_via": ""}
_krs_lock = threading.Lock()
_KR_OP_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_KR_OP_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler(
    {"http": "http://127.0.0.1:7897", "https": "http://127.0.0.1:7897"}))
_krs_proxy = [0.0, False]
def _kr_opener():
    """本機有Clash(7897)就走代理, 伺服器沒有就直連; 探测結果快取60秒."""
    now = time.time()
    if now - _krs_proxy[0] > 60:
        ok = False
        try:
            s = socket.create_connection(("127.0.0.1", 7897), timeout=1)
            s.close()
            ok = True
        except OSError:
            pass
        _krs_proxy[0], _krs_proxy[1] = now, ok
    return _KR_OP_PROXY if _krs_proxy[1] else _KR_OP_DIRECT

def _kr_jwt():
    """韓服token熱重載: 依序 kr_jwt.txt -> kr_token_new.txt (網頁目錄/桌面), 覆蓋檔案即換."""
    with _krs_lock:
        for fn in ("kr_jwt.txt", "kr_token_new.txt"):
            for p in (os.path.join(WS, fn), os.path.join(WS, "kr_" + fn),
                      r"C:\Users\Administrator\Desktop\TradeHouseProbe\kr_token_new.txt"):
                try:
                    mt = os.path.getmtime(p)
                except OSError:
                    continue
                if _krs["tok_fn"] and p.endswith(_krs["tok_fn"]) and mt <= _krs["tok_mt"]:
                    return _krs["tok"]
                try:
                    with open(p, encoding="utf-8") as f:
                        t = f.read().strip()
                except OSError:
                    continue
                if not t:
                    continue
                if not t.upper().startswith("JWT "):
                    t = "JWT " + t
                _krs.update(tok=t, tok_mt=mt, tok_fn=fn)
                return t
    return _krs["tok"]

def _kr_fetch_sales(key, sid):
    """抓某物品在某市場的挂單 (NC pages API, 2026-12-28 探測確認的body格式). 失敗回None."""
    tok = _kr_jwt()
    if not tok:
        with _krs_lock:
            _krs["st_bad"] = True
            _krs["st_err"] = "無韓服token (kr_jwt.txt / kr_token_new.txt)"
        return None
    hdrs = {"Content-Type": "application/json", "Accept": "application/json",
            "Accept-Encoding": "identity", "User-Agent": "NCMop-kr/1.0 (th-dash)",
            "Authorization": tok}
    sales = []
    for pg in range(1, _KRS_MAXPAGES + 1):
        body = json.dumps({"game_server_id": str(sid), "page_no": pg, "page_size": 100,
                           "game_item_keys": str(key),
                           "sort": {"key": "SalePrice", "order_by": "ASC"}}).encode("utf-8")
        rq = urllib.request.Request("https://api.g.nc.com/trade/v1.0/sales/valid/pages",
                                    data=body, headers=hdrs, method="POST")
        try:
            with _kr_opener().open(rq, timeout=25) as r:
                j = json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            txt = e.read().decode("utf-8", "replace")
            with _krs_lock:   # 出錯 -> 全域冷卻, 避免多人同時打爆NC
                _krs["glob"] = max(_krs["glob"], time.time() + (600 if "3325" in txt else 300))
                _krs["st_bad"] = True   # 韓服挂單通道心跳狀態 (與臺服 _fb 同邏輯)
                _krs["st_err"] = "HTTP %d %s" % (e.code, txt.replace("\n", " ")[:70])
            return None
        except (urllib.error.URLError, OSError) as e:
            with _krs_lock:
                _krs["glob"] = max(_krs["glob"], time.time() + 120)
                _krs["st_bad"] = True
                _krs["st_err"] = "%s: %s" % (type(e).__name__, str(e)[:60])
            return None
        sl = j.get("sales") or []
        sales.extend(s for s in sl if isinstance(s, dict))
        if not j.get("has_next_page"):
            break
        time.sleep(0.34)
    with _krs_lock:   # 抓取成功 -> 通道在线 (网页「挂单在线」指示心跳)
        _krs["st_ok"] = time.time()
        _krs["st_bad"] = False
        _krs["st_err"] = ""
        _krs["st_via"] = "Clash隧道" if _krs_proxy[1] else "直连"
    return sales

def kr_sales(key, sid):
    """韓服挂單明細 (帶30分快取), 回傳list; 供 /api/kr/sales."""
    key, sid = str(key), str(sid)
    if not (key.isdigit() and sid.lstrip("-").isdigit()):
        return []
    ck = (key, sid)
    now = time.time()
    with _krs_lock:
        ent = _krs["cache"].get(ck)
        if ent and now - ent[0] < _KRS_TTL:
            return ent[1]
        neg = _krs["neg"].get(ck)
        if neg and now - neg[0] < _KRS_NEG_TTL:
            return []
        if now < _krs["glob"]:                       # 全域冷卻中: 有舊快取就給舊的
            return ent[1] if ent else []
        wait = _krs["next"] - now
        if wait > 0:
            time.sleep(min(wait, 2.0))
        _krs["next"] = time.time() + _KRS_MIN_IV
    sales = _kr_fetch_sales(key, sid)
    with _krs_lock:
        if sales is None:
            _krs["neg"][ck] = (time.time(), 0)
        else:
            _krs["cache"][ck] = (time.time(), sales)
            _krs["neg"].pop(ck, None)
        if len(_krs["cache"]) > 3000:                # 防快取无限增長
            _krs["cache"] = dict(list(_krs["cache"].items())[-1500:])
    return sorted(sales or [], key=lambda r: float(r.get("unit_price") or 0))


# ==================== 國際服 (GL) 交易行 — 與臺服/韓服完全隔離的獨立區塊 ====================
# 數據: th_out/price_history_gl_all.csv (由 th_live_gl.py 采集; 不存在也不報錯)
# 挂單明細: 按需實時抓 NC (與韓服同套路, 獨立 token/快取/節流, 互不干擾)
# 國際服區服結構未確認 -> 全部由 gl_config.json 配置 (探測後寫入):
#   {"majors":["歐服","亞服","北美西","北美東","南美"],   # 大區清單(前端區服下拉分組順序)
#    "servers": [[sid,"名稱"],...], "regions":[{"n","sid","f","g"}], "xregions":[{"n","sid","f","g"}],
#    "world_ah": [70,60], "world_exch": [90,80]}   # g=區服歸屬大區; world 列表: 第1個=魔族世界, 第2個=天族世界
#   "worlds": [{"sid","f","t","g"}...] — 20個世界sid明細 (5大區×天魔×AH/兌換); t=ah/exch, g=大區.
#   世界sid個位數=大區偏移: 0亞服/1北美東/2北美西/3歐服/4南美 (world_ah/exch 為預設亞服).
# 物品名沿用台服/韓服 catalog (item key 三服相通). 未配置時 GL 區塊自動降級為空.
GL_CFG_PATH = os.path.join(WS, "gl_config.json")
def _gl_load_cfg():
    try:
        with open(GL_CFG_PATH, encoding="utf-8-sig") as f:
            c = json.load(f)
        return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}
def _gl_servers(cfg=None):
    out = []
    for ent in ((cfg if cfg is not None else _gl_load_cfg()).get("servers") or []):
        try:
            out.append((int(ent[0]), str(ent[1] if len(ent) > 1 else ent[0])))
        except (TypeError, ValueError, IndexError):
            continue
    return out
def _gl_cfg_ints(v, default):
    try:
        out = [int(x) for x in (v or [])]
        return out or default
    except (TypeError, ValueError):
        return default
_glc0 = _gl_load_cfg()
GL_SERVERS = _gl_servers(_glc0)
GL_REGIONS = _glc0.get("regions") or []
GL_XREGIONS = _glc0.get("xregions") or []
GL_WORLD_AH = _gl_cfg_ints(_glc0.get("world_ah"), [70, 60])
GL_WORLD_EXCH = _gl_cfg_ints(_glc0.get("world_exch"), [90, 80])
IDX_GL = Index(os.path.join(DST, "price_history_gl_all.csv"))
log("國際服索引: rows=%d last=%s cfg=%s" % (IDX_GL.total_rows, IDX_GL.last_ts or "(無)",
                                             "on" if GL_SERVERS else "off"))

# ---- 國際服挂單按需抓取 (獨立 token 熱重載 / 快取30分 / 節流1/3s / 出錯全域冷卻) ----
_GLS_TTL, _GLS_NEG_TTL, _GLS_MIN_IV, _GLS_MAXPAGES = 1800, 120, 1.0 / 3.0, 5
_gls = {"cache": {}, "neg": {}, "glob": 0.0, "next": 0.0, "tok": "", "tok_mt": -1.0, "tok_fn": "",
        "st_ok": 0.0, "st_bad": False, "st_err": "", "st_via": ""}
_gls_lock = threading.Lock()
_GL_OP_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_GL_OP_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler(
    {"http": "http://127.0.0.1:7897", "https": "http://127.0.0.1:7897"}))
_gls_proxy = [0.0, False]
def _gl_opener():
    """本機有Clash(7897)就走代理, 伺服器沒有就直連; 探测結果快取60秒."""
    now = time.time()
    if now - _gls_proxy[0] > 60:
        ok = False
        try:
            s = socket.create_connection(("127.0.0.1", 7897), timeout=1)
            s.close()
            ok = True
        except OSError:
            pass
        _gls_proxy[0], _gls_proxy[1] = now, ok
    return _GL_OP_PROXY if _gls_proxy[1] else _GL_OP_DIRECT

def _gl_jwt():
    """國際服token熱重載: 依序 gl_jwt.txt -> gl_token_new.txt (網頁目錄/桌面), 覆蓋檔案即換."""
    with _gls_lock:
        for fn in ("gl_jwt.txt", "gl_token_new.txt"):
            for p in (os.path.join(WS, fn), os.path.join(WS, "gl_" + fn),
                      r"C:\Users\Administrator\Desktop\TradeHouseProbe\gl_token_new.txt"):
                try:
                    mt = os.path.getmtime(p)
                except OSError:
                    continue
                if _gls["tok_fn"] and p.endswith(_gls["tok_fn"]) and mt <= _gls["tok_mt"]:
                    return _gls["tok"]
                try:
                    with open(p, encoding="utf-8") as f:
                        t = f.read().strip()
                except OSError:
                    continue
                if not t:
                    continue
                if not t.upper().startswith("JWT "):
                    t = "JWT " + t
                _gls.update(tok=t, tok_mt=mt, tok_fn=fn)
                return t
    return _gls["tok"]

def _gl_fetch_sales(key, sid):
    """抓某物品在某市場的挂單 (NC pages API, 與韓服同格式). 失敗回None."""
    tok = _gl_jwt()
    if not tok:
        with _gls_lock:
            _gls["st_bad"] = True
            _gls["st_err"] = "無國際服token (gl_jwt.txt / gl_token_new.txt)"
        return None
    hdrs = {"Content-Type": "application/json", "Accept": "application/json",
            "Accept-Encoding": "identity", "User-Agent": "NCMop-gl/1.0 (th-dash)",
            "Authorization": tok}
    sales = []
    for pg in range(1, _GLS_MAXPAGES + 1):
        body = json.dumps({"game_server_id": str(sid), "page_no": pg, "page_size": 100,
                           "game_item_keys": str(key),
                           "sort": {"key": "SalePrice", "order_by": "ASC"}}).encode("utf-8")
        rq = urllib.request.Request("https://api.g.nc.com/trade/v1.0/sales/valid/pages",
                                    data=body, headers=hdrs, method="POST")
        try:
            with _gl_opener().open(rq, timeout=25) as r:
                j = json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            txt = e.read().decode("utf-8", "replace")
            with _gls_lock:   # 出錯 -> 全域冷卻, 避免多人同時打爆NC
                _gls["glob"] = max(_gls["glob"], time.time() + (600 if "3325" in txt else 300))
                _gls["st_bad"] = True   # 國際服挂單通道心跳狀態 (與臺服 _fb 同邏輯)
                _gls["st_err"] = "HTTP %d %s" % (e.code, txt.replace("\n", " ")[:70])
            return None
        except (urllib.error.URLError, OSError) as e:
            with _gls_lock:
                _gls["glob"] = max(_gls["glob"], time.time() + 120)
                _gls["st_bad"] = True
                _gls["st_err"] = "%s: %s" % (type(e).__name__, str(e)[:60])
            return None
        sl = j.get("sales") or []
        sales.extend(s for s in sl if isinstance(s, dict))
        if not j.get("has_next_page"):
            break
        time.sleep(0.34)
    with _gls_lock:   # 抓取成功 -> 通道在线 (网页「挂单在线」指示心跳)
        _gls["st_ok"] = time.time()
        _gls["st_bad"] = False
        _gls["st_err"] = ""
        _gls["st_via"] = "Clash隧道" if _gls_proxy[1] else "直连"
    return sales

def gl_sales(key, sid):
    """國際服挂單明細 (帶30分快取), 回傳list; 供 /api/gl/sales."""
    key, sid = str(key), str(sid)
    if not (key.isdigit() and sid.lstrip("-").isdigit()):
        return []
    ck = (key, sid)
    now = time.time()
    with _gls_lock:
        ent = _gls["cache"].get(ck)
        if ent and now - ent[0] < _GLS_TTL:
            return ent[1]
        neg = _gls["neg"].get(ck)
        if neg and now - neg[0] < _GLS_NEG_TTL:
            return []
        if now < _gls["glob"]:                       # 全域冷卻中: 有舊快取就給舊的
            return ent[1] if ent else []
        wait = _gls["next"] - now
        if wait > 0:
            time.sleep(min(wait, 2.0))
        _gls["next"] = time.time() + _GLS_MIN_IV
    sales = _gl_fetch_sales(key, sid)
    with _gls_lock:
        if sales is None:
            _gls["neg"][ck] = (time.time(), 0)
        else:
            _gls["cache"][ck] = (time.time(), sales)
            _gls["neg"].pop(ck, None)
        if len(_gls["cache"]) > 3000:                # 防快取无限增長
            _gls["cache"] = dict(list(_gls["cache"].items())[-1500:])
    return sorted(sales or [], key=lambda r: float(r.get("unit_price") or 0))


# ---- 三服状态汇总: 交易行采集心跳 + 挂单通道在线状态 (/api/visits 与后台总览共用) ----
def _feed_of(fn, now, kind):
    """读采集程序状态文件 -> (在线0/1, 错误说明). 三服状态文件格式不同:
    tw=live_status.json (ok布尔+hb心跳), kr=live_status_kr.json (ts时间戳+servers_ok成功数), gl=live_status_gl.json (ok成功市场数+hb)."""
    try:
        st = json.load(open(os.path.join(DST, fn), encoding="utf-8"))
    except Exception:
        return 0, "抓取程序无响应"
    if kind == "tw":   # 心跳超过300秒视为失联 (抓取每小时一轮, 心跳每60秒滴答)
        on = bool(st.get("ok")) and now - float(st.get("hb", 0) or 0) < 300
        return (1, "") if on else (0, str(st.get("err") or "") or "抓取程序无响应")
    if kind == "kr":   # 韓服: ts为最后周期时间; 成功市场数为0 或 心跳超过1800秒(两周期)视为失联
        try:
            age = now - time.mktime(time.strptime(str(st.get("ts", "")), "%Y-%m-%d %H:%M:%S"))
        except Exception:
            return 0, "状态文件无有效时间戳"
        ok_n = int(st.get("servers_ok") or 0)
        if ok_n <= 0:
            return 0, str(st.get("error") or "") or "所有市場抓取失敗"
        if age > 1800:
            return 0, "心跳过期中 (%d 秒未更新)" % int(age)
        return 1, ""
    on = bool(st.get("ok")) and now - float(st.get("hb", 0) or 0) < 1500   # 國際服: 心跳超过1500秒视为失联
    return (1, "") if on else (0, str(st.get("err_msg") or st.get("err") or "") or "抓取程序无响应")

def _sales_of(sd, now):
    """挂单通道在线状态 — 三服同逻辑(与臺服一致): 探测/点击成功过且之后没失败、不在全域冷却 = 在线."""
    if sd.get("st_ok") and not sd.get("st_bad") and now >= sd.get("glob", 0):
        return 1, "最後成功 %s · %s" % (time.strftime("%H:%M", time.localtime(sd["st_ok"])), sd.get("st_via") or "?")
    return 0, sd.get("st_err") or "等待首次探测"

def _kr_probe_loop():
    """韓服挂单通道心跳: 每30分钟探一次 (同臺服 _fb_probe_loop), 供网页「挂单在线/离线」指示."""
    while True:
        try:
            _kr_fetch_sales("610530010", 12001)
        except Exception:
            pass
        time.sleep(1800)

def _gl_probe_loop():
    """國際服挂单通道心跳: 每30分钟探一次 (同臺服 _fb_probe_loop), 供网页「挂单在线/离线」指示.
    探测用 sid 70 (亞服魔族世界市场, 有挂单); 80/90为兑换市场无挂单故不用."""
    while True:
        try:
            _gl_fetch_sales("610530010", 70)
        except Exception:
            pass
        time.sleep(1800)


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

KOOK_W_HTML = (
    '<style>'
    '#kookw{position:fixed;right:14px;bottom:14px;z-index:2400;display:flex;flex-direction:column;align-items:flex-end}'
    '#kookw iframe{border:0;border-radius:12px;box-shadow:0 12px 40px rgba(0,0,0,.45);background:#fff;display:block}'
    '#kookx{margin-bottom:6px;width:28px;height:28px;border-radius:50%;border:1px solid #2a3a55;background:#141c2b;color:#fff;cursor:pointer;font-size:13px;line-height:1}'
    # From Uiverse.io by Spacious74 - https://uiverse.io/Spacious74/horrible-horse-4
    # MIT License, Copyright (c) Spacious74 (VishalS)
    '<!-- From Uiverse.io by Spacious74 - https://uiverse.io/Spacious74/horrible-horse-4 '
    'MIT License, Copyright (c) Spacious74 (VishalS) -->'
    '#kookopen{display:none;position:fixed;right:14px;bottom:14px;z-index:2400;'
    'padding:0.6em 0.8em;border-radius:0.5em;border:3px solid transparent;'
    'background:linear-gradient(#141c2b,#141c2b) padding-box,linear-gradient(90deg,#03a9f4,#f441a5) border-box;'
    'color:#fff;cursor:pointer;font-size:13px;box-shadow:2px 2px 3px #000000b4}'
    '#kookopen::before{content:"";position:absolute;inset:0;margin:auto;border-radius:0.9em;'
    'z-index:-10;filter:blur(0);transition:filter 0.4s ease}'
    '#kookopen:hover::before{background:linear-gradient(90deg,#03a9f4,#f441a5);filter:blur(1.2em)}'
    '#kookopen:active::before{filter:blur(0.2em)}'
    '@media(max-width:640px){#kookw iframe{width:calc(100vw - 28px) !important;height:55vh !important}}'
    '</style>'
    '<div id="kookw">'
    '<button id="kookx" title="收起" onclick="document.getElementById(\'kookw\').style.display=\'none\';document.getElementById(\'kookopen\').style.display=\'block\'">✕</button>'
    '<iframe src="https://kookapp.cn/widget?id=6801634581658106&theme=light" width="350" height="500" allowtransparency="true" frameborder="0" loading="lazy"></iframe>'
    '</div>'
    '<button id="kookopen" onclick="document.getElementById(\'kookw\').style.display=\'flex\';this.style.display=\'none\'">💬 Kook 群</button>'
    '<script>(function(){try{if(window.matchMedia&&matchMedia("(max-width:640px)").matches){document.getElementById("kookw").style.display="none";document.getElementById("kookopen").style.display="block";}}catch(e){}})();</script>'
)
def _ssr_page(title, desc, canonical, body, extra_js=""):
    nav = ('<nav class="nav"><a class="brand" href="/"><img src="/logo_icon.png" alt="logo">Aion2交易行行情</a>'
           '<span class="links"><a href="/">行情主頁</a><a href="/rank">價格榜單</a>'
           '<a href="/item">物品百科</a><a href="/news">游戏资讯</a><a href="/guide">攻略說明</a></span></nav>')
    foot = ('<footer>© 2026 aion2trade.asia · '
            '<a href="/item">物品百科</a> · <a href="/rank">價格榜單</a> · <a href="/news">游戏资讯</a> · <a href="/guide">攻略說明</a> · '
            '<a href="https://beian.miit.gov.cn/" target="_blank" rel="noopener">京ICP备2025111925号-3</a></footer>')
    css = """
:root{color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:#0b1020;color:#dfe6f5;font:14px/1.7 "Microsoft YaHei",system-ui,sans-serif}
a{color:#7fb0ff;text-decoration:none}a:hover{text-decoration:underline}
.wrap{max-width:960px;margin:0 auto;padding:0 16px}
.nav{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;padding:14px 16px;max-width:960px;margin:0 auto;border-bottom:1px solid #1d2742}
.nav .brand{display:flex;align-items:center;gap:8px;font-weight:700;font-size:16px;color:#fff}
.nav .brand img{width:26px;height:26px}
.nav .links a{margin-left:12px;padding:3px 8px;background:#000;border:2px solid yellow;border-radius:0.8em;color:#fff;font-weight:bolder;font-size:12px;text-decoration:none;display:inline-block;transition:cubic-bezier(0.68,-0.55,0.265,1.55) 0.4s;box-shadow:-2px 2px 0 0 yellow}
.nav .links a:hover{transform:translate(2px,-2px);text-decoration:none}
@media(max-width:600px){.nav .links a{transition:none;transform:none}}
h1{font-size:22px;margin:18px 0 6px}h2{font-size:17px;margin:26px 0 8px}
.card{background:#121a30;border:1px solid #1d2742;border-radius:10px;padding:16px;margin:14px 0}
.price{font-size:30px;font-weight:700;color:#ffd479}
.up{color:#5ad17f}.dn{color:#ff7a7a}.mut{color:#8494b5;font-size:12px}
table{width:100%;border-collapse:separate;border-spacing:0;background:#030712;border:1px solid #1d2742;border-radius:10px;overflow:hidden}td,th{padding:6px 8px;border-bottom:1px solid #1d2742;text-align:left}
tr:last-child td{border-bottom:none}
.pag{margin:18px 0}.pag a{display:inline-block;padding:4px 10px;margin-right:6px;border:1px solid #2a3558;border-radius:6px}
.itemgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:8px}
.itemgrid a{display:block;padding:8px 10px;background:#121a30;border:1px solid #1d2742;border-radius:8px;color:#dfe6f5}
.itemgrid a:hover{border-color:#3b5998;text-decoration:none}
@media(max-width:640px){.itemgrid{grid-template-columns:repeat(2,1fr)}.itemgrid a{padding:7px 8px}.itemgrid .mut{font-size:11px;word-break:break-all}}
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
@media(max-width:640px){.earch input{font-size:16px;height:38px}}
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
/* From Uiverse.io by jaykdoe - https://uiverse.io/jaykdoe/tasty-dragon-12
   MIT License, Copyright (c) jaykdoe
   星空打底 (.container/.stars 改名 .starbg/.st1-.st3, fixed 作页面背层) */
  .starbg{position:fixed;top:0;left:0;width:100%;height:100%;z-index:-1;
    background:radial-gradient(ellipse at bottom,#1b2735 0%,#090a0f 100%);overflow:hidden}
  .starbg .st1{position:absolute;width:1px;height:1px;background:transparent;box-shadow:
    501px 811px #fff,1450px 1324px #fff,1093px 1780px #fff,1469px 678px #fff,904px 741px #fff,1160px 781px #fff,
    1841px 1962px #fff,1630px 1667px #fff,1788px 676px #fff,367px 1734px #fff,1343px 156px #fff,1283px 1142px #fff,
    1062px 378px #fff,1395px 467px #fff,1017px 1891px #fff,137px 1114px #fff,1767px 1403px #fff,1543px 11px #fff,
    1078px 181px #fff,1189px 1574px #fff,1697px 1551px #fff,439px 472px #fff,1491px 677px #fff,1364px 599px #fff,
    34px 382px #fff,1221px 1584px #fff,1266px 1499px #fff,169px 1907px #fff,1219px 1125px #fff,659px 18px #fff,
    1731px 1959px #fff,332px 1216px #fff,1913px 788px #fff,80px 712px #fff,326px 1605px #fff,574px 1502px #fff,
    473px 1653px #fff,404px 975px #fff,322px 1797px #fff,425px 1321px #fff,1121px 1797px #fff,731px 647px #fff,
    891px 1584px #fff,1523px 109px #fff,1379px 244px #fff,865px 1064px #fff,493px 956px #fff,624px 1380px #fff,
    440px 619px #fff,1630px 767px #fff,955px 1196px #fff,62px 729px #fff,126px 946px #fff,1256px 896px #fff,
    1444px 256px #fff,661px 1628px #fff,1078px 1716px #fff,300px 737px #fff,1734px 413px #fff,1296px 129px #fff,
    1771px 1678px #fff,977px 1764px #fff,1879px 549px #fff,665px 1531px #fff,89px 701px #fff,1084px 1183px #fff,
    1597px 1576px #fff,1354px 1774px #fff,554px 1471px #fff,1469px 287px #fff,887px 106px #fff,1962px 766px #fff,
    638px 805px #fff,1651px 741px #fff,1517px 1826px #fff,24px 1152px #fff,507px 558px #fff,1262px 652px #fff,
    246px 1048px #fff,1077px 421px #fff,1866px 1847px #fff,1986px 1561px #fff,704px 632px #fff,1991px 1875px #fff,
    1227px 395px #fff,45px 1116px #fff,247px 786px #fff,890px 607px #fff,787px 1235px #fff,557px 524px #fff,
    1582px 1285px #fff,1725px 1366px #fff,952px 747px #fff,251px 458px #fff,1500px 1250px #fff,1999px 1734px #fff,
    1336px 1955px #fff,1705px 1464px #fff,728px 697px #fff,594px 510px #fff,1345px 1990px #fff,1919px 1803px #fff,
    1117px 966px #fff,1629px 97px #fff,1046px 1196px #fff,810px 1092px #fff,722px 976px #fff,406px 18px #fff,
    1665px 1860px #fff,1758px 1628px #fff,1183px 463px #fff,564px 239px #fff,13px 1767px #fff,1482px 1472px #fff,
    1700px 347px #fff,1362px 244px #fff,1141px 1708px #fff,22px 885px #fff,374px 1309px #fff,1034px 1037px #fff,
    1725px 1086px #fff,1343px 1921px #fff,596px 903px #fff,1061px 478px #fff,18px 1409px #fff,729px 1364px #fff,
    264px 911px #fff,677px 1442px #fff,123px 33px #fff,1303px 646px #fff,1945px 792px #fff,1305px 938px #fff,
    918px 1536px #fff,620px 948px #fff,183px 646px #fff,695px 687px #fff,881px 272px #fff,1521px 1212px #fff,
    1423px 1022px #fff,1545px 1271px #fff,1393px 348px #fff,685px 1910px #fff,1446px 856px #fff,73px 1201px #fff,
    736px 999px #fff,673px 796px #fff,469px 850px #fff,1912px 142px #fff,1278px 664px #fff,184px 1990px #fff,
    1173px 1312px #fff,782px 1879px #fff,323px 1035px #fff,611px 908px #fff,565px 1449px #fff,748px 1713px #fff,
    1047px 490px #fff,1040px 1872px #fff,1818px 1659px #fff,1806px 1327px #fff,386px 575px #fff,1550px 463px #fff,
    148px 687px #fff,651px 1683px #fff,1588px 1194px #fff,1831px 2px #fff,581px 876px #fff,1396px 1743px #fff,
    1212px 1810px #fff,421px 1920px #fff,658px 1461px #fff,1859px 1809px #fff,1456px 388px #fff,186px 1627px #fff,
    1528px 1145px #fff,171px 97px #fff,674px 1072px #fff,676px 1052px #fff,1165px 1131px #fff,1088px 781px #fff,
    1231px 948px #fff,330px 257px #fff,426px 1046px #fff,549px 652px #fff,1338px 74px #fff,1749px 364px #fff,
    931px 369px #fff,383px 1428px #fff,1558px 389px #fff,927px 133px #fff,234px 1888px #fff,1785px 1617px #fff,
    556px 643px #fff,401px 275px #fff,406px 1644px #fff,1253px 1852px #fff,1599px 883px #fff,744px 1721px #fff,
    524px 1297px #fff,1226px 1177px #fff,1679px 55px #fff,874px 1811px #fff,838px 790px #fff,1241px 430px #fff,
    1676px 652px #fff,1191px 568px #fff,53px 1990px #fff,1163px 237px #fff,61px 223px #fff,592px 456px #fff,
    1844px 271px #fff,1324px 1488px #fff,1373px 717px #fff,1822px 709px #fff,1464px 941px #fff,1445px 1118px #fff,
    991px 1414px #fff,1964px 1076px #fff,108px 172px #fff,641px 1722px #fff,1539px 427px #fff,1697px 45px #fff,
    1301px 1353px #fff,1060px 329px #fff,967px 1396px #fff,493px 301px #fff,1228px 1406px #fff,1211px 1653px #fff,
    444px 1822px #fff,1746px 353px #fff,1449px 381px #fff,671px 887px #fff,650px 138px #fff,30px 1839px #fff,
    1094px 1405px #fff,273px 796px #fff,1618px 1964px #fff,1045px 1849px #fff,1472px 1155px #fff,1529px 1312px #fff,
    728px 448px #fff,44px 1908px #fff,691px 818px #fff,254px 293px #fff,1981px 1133px #fff,1307px 375px #fff,
    196px 316px #fff,1241px 1975px #fff,1138px 1706px #fff,1769px 463px #fff,1768px 1428px #fff,1730px 590px #fff,
    1780px 523px #fff,1862px 1526px #fff,1613px 909px #fff,1266px 1781px #fff,470px 352px #fff,699px 1682px #fff,
    1002px 614px #fff,1209px 133px #fff,1842px 518px #fff,1422px 1836px #fff,1720px 1901px #fff,470px 1788px #fff,
    1355px 1387px #fff,146px 1162px #fff,933px 80px #fff,681px 1063px #fff,313px 1341px #fff,740px 1498px #fff,
    168px 1014px #fff,345px 1355px #fff,1498px 1562px #fff,1626px 1358px #fff,890px 403px #fff,663px 562px #fff,
    1481px 168px #fff,22px 719px #fff,774px 1041px #fff,1899px 829px #fff,430px 158px #fff,430px 361px #fff,
    1592px 1334px #fff,224px 323px #fff,1639px 1131px #fff,7px 271px #fff,1646px 1514px #fff,1605px 1444px #fff,
    1820px 1665px #fff,1549px 1641px #fff,1609px 1377px #fff,486px 1098px #fff,229px 613px #fff,542px 1694px #fff,
    318px 256px #fff,1861px 918px #fff,889px 892px #fff,442px 1524px #fff,19px 422px #fff,1935px 1908px #fff,
    828px 109px #fff,862px 1248px #fff,1275px 560px #fff,906px 63px #fff,337px 1605px #fff,1691px 918px #fff,
    1414px 679px #fff,1726px 749px #fff,1540px 1149px #fff,1337px 1466px #fff,446px 430px #fff,676px 1616px #fff,
    840px 326px #fff,976px 977px #fff,1840px 642px #fff,1273px 804px #fff,1071px 928px #fff,1292px 1675px #fff,
    29px 1148px #fff,1585px 135px #fff,1007px 563px #fff,1035px 78px #fff,1174px 574px #fff,120px 1304px #fff,
    845px 1292px #fff,861px 540px #fff,234px 232px #fff,1940px 1367px #fff,759px 639px #fff,1775px 1381px #fff,
    906px 372px #fff,1104px 1165px #fff,1524px 911px #fff,1882px 330px #fff,1389px 700px #fff,300px 1629px #fff,
    220px 1614px #fff,563px 140px #fff,1611px 1586px #fff,793px 1316px #fff,325px 1070px #fff,1722px 1462px #fff,
    1406px 1120px #fff,1169px 1768px #fff,1956px 1053px #fff,959px 1587px #fff,585px 1566px #fff,370px 204px #fff,
    1606px 1416px #fff,443px 1606px #fff,1499px 1102px #fff,1943px 105px #fff,1121px 1594px #fff,1512px 32px #fff,
    871px 1425px #fff,433px 100px #fff,294px 1471px #fff,1688px 1755px #fff,1666px 591px #fff,1034px 300px #fff,
    734px 1178px #fff,1342px 313px #fff,1616px 1590px #fff,1763px 1472px #fff,632px 1935px #fff,1708px 872px #fff,
    1871px 915px #fff,1829px 1020px #fff,1599px 578px #fff,42px 585px #fff,1163px 1382px #fff,1744px 1272px #fff,
    984px 1426px #fff,1786px 1584px #fff,1813px 379px #fff,1867px 1127px #fff,97px 567px #fff,626px 988px #fff,
    1178px 79px #fff,1703px 211px #fff,961px 1785px #fff,110px 975px #fff,953px 1941px #fff,1027px 1790px #fff,
    1665px 107px #fff,11px 964px #fff,1718px 1147px #fff,21px 1728px #fff,1358px 1922px #fff,872px 65px #fff,
    1191px 1635px #fff,762px 681px #fff,1519px 1033px #fff,906px 566px #fff,1074px 657px #fff,1093px 415px #fff,
    51px 198px #fff,1075px 1418px #fff,1547px 1070px #fff,225px 920px #fff,850px 1974px #fff,981px 595px #fff,
    1425px 131px #fff,460px 917px #fff,56px 495px #fff,714px 428px #fff,920px 493px #fff,470px 1521px #fff,
    532px 821px #fff,1905px 71px #fff,883px 1501px #fff,294px 196px #fff,381px 1999px #fff,332px 793px #fff,
    1246px 408px #fff,233px 149px #fff,315px 231px #fff,1594px 1302px #fff,696px 1585px #fff,791px 136px #fff,
    479px 199px #fff,1627px 1413px #fff,1824px 924px #fff,1631px 342px #fff,1251px 1151px #fff,284px 1781px #fff,
    497px 1052px #fff,204px 1161px #fff,646px 1499px #fff,1762px 558px #fff,854px 1833px #fff,883px 945px #fff,
    44px 982px #fff,1101px 834px #fff,515px 1748px #fff,1578px 1435px #fff,819px 1258px #fff,776px 670px #fff,
    115px 385px #fff,1478px 434px #fff,885px 20px #fff,192px 1513px #fff,78px 1129px #fff,1774px 1105px #fff,
    955px 1149px #fff,1817px 1929px #fff,1106px 1832px #fff,1107px 1997px #fff,94px 23px #fff,243px 982px #fff,
    43px 1972px #fff,1798px 673px #fff,1131px 1589px #fff,841px 14px #fff,826px 345px #fff,687px 56px #fff,
    1084px 32px #fff,1887px 1878px #fff,153px 526px #fff,1828px 253px #fff,1947px 1105px #fff,886px 700px #fff,
    1307px 1723px #fff,1274px 651px #fff,1530px 837px #fff,1699px 1637px #fff,1703px 1331px #fff,1929px 1557px #fff,
    1763px 737px #fff,1118px 1680px #fff,1545px 692px #fff,1462px 1092px #fff,208px 1667px #fff,1393px 859px #fff,
    186px 1794px #fff,351px 1199px #fff,642px 1995px #fff,1061px 1726px #fff,1708px 115px #fff,1233px 1305px #fff,
    637px 1786px #fff,1730px 603px #fff,75px 1240px #fff,1704px 1326px #fff,584px 346px #fff,438px 1554px #fff,
    561px 513px #fff,1382px 225px #fff,467px 1674px #fff,1403px 815px #fff,1546px 1835px #fff,127px 1119px #fff,
    276px 591px #fff,688px 1458px #fff,765px 646px #fff,474px 984px #fff,171px 361px #fff,94px 1480px #fff,
    1962px 1666px #fff,909px 1037px #fff,1725px 222px #fff,253px 1355px #fff,1892px 1901px #fff,275px 1847px #fff,
    28px 1184px #fff,1725px 1382px #fff,882px 647px #fff,1935px 1046px #fff,10px 344px #fff,292px 1328px #fff,
    127px 1352px #fff,752px 929px #fff,1589px 384px #fff,284px 1829px #fff,381px 820px #fff,1229px 1125px #fff,
    777px 429px #fff,1811px 1499px #fff,1573px 287px #fff,295px 756px #fff,389px 616px #fff,781px 41px #fff,
    1092px 333px #fff,794px 1588px #fff,386px 1847px #fff,1802px 710px #fff,662px 60px #fff,640px 264px #fff,
    463px 746px #fff,1859px 799px #fff,763px 37px #fff,639px 396px #fff,357px 1071px #fff,1190px 1430px #fff,
    1814px 257px #fff,1382px 235px #fff,606px 1304px #fff,1939px 1470px #fff,1124px 349px #fff,307px 1567px #fff,
    310px 1323px #fff,1145px 922px #fff,1196px 1922px #fff,1647px 544px #fff,788px 1337px #fff,257px 632px #fff,
    1413px 414px #fff,590px 620px #fff,582px 794px #fff,1702px 1481px #fff,1055px 53px #fff,157px 346px #fff,
    50px 1901px #fff,1038px 1369px #fff,796px 1941px #fff,215px 194px #fff,1567px 1538px #fff,367px 800px #fff,
    1044px 489px #fff,1109px 1712px #fff,524px 327px #fff,525px 1252px #fff,1475px 1240px #fff,529px 436px #fff,
    795px 834px #fff,122px 1371px #fff,79px 482px #fff,520px 1249px #fff,336px 1878px #fff,188px 944px #fff,
    325px 1259px #fff,1491px 1942px #fff,620px 1054px #fff,1606px 1153px #fff,1448px 502px #fff,53px 1381px #fff,
    107px 1670px #fff,1380px 618px #fff,967px 1557px #fff,1116px 1722px #fff,1174px 1044px #fff,1805px 717px #fff,
    663px 394px #fff,1848px 1007px #fff,389px 802px #fff,49px 392px #fff,1650px 852px #fff,1678px 1012px #fff,
    335px 1009px #fff,1818px 1631px #fff,1568px 742px #fff,1162px 1991px #fff,52px 1190px #fff,1401px 928px #fff,
    119px 1549px #fff,537px 1529px #fff,2px 1709px #fff,122px 387px #fff,543px 2px #fff,27px 1971px #fff,
    507px 1377px #fff,1362px 1080px #fff,1031px 1544px #fff,1631px 1174px #fff,1603px 312px #fff,1626px 1422px #fff,
    1430px 615px #fff,1958px 1431px #fff,1946px 1412px #fff,1848px 247px #fff,984px 1808px #fff,1396px 225px #fff,
    319px 717px #fff,1252px 875px #fff,1619px 156px #fff,951px 1971px #fff,386px 355px #fff,1406px 1151px #fff,
    273px 1538px #fff,844px 1570px #fff,947px 151px #fff,1363px 525px #fff,209px 307px #fff,1923px 1718px #fff,
    993px 1741px #fff,1513px 353px #fff,1353px 61px #fff,664px 352px #fff,1382px 359px #fff,1487px 1707px #fff,
    657px 1045px #fff,1107px 490px #fff,1834px 1176px #fff,837px 1438px #fff,1947px 448px #fff,1196px 333px #fff,
    151px 555px #fff,18px 992px #fff,458px 748px #fff,1801px 890px #fff,1093px 1012px #fff,315px 1101px #fff,
    194px 323px #fff,754px 292px #fff,1737px 7px #fff,40px 840px #fff,1170px 805px #fff,176px 1753px #fff,
    805px 1148px #fff,1578px 1271px #fff,367px 1494px #fff,363px 1111px #fff,1955px 243px #fff,1451px 1093px #fff,
    375px 617px #fff,1223px 720px #fff,1178px 13px #fff,1456px 865px #fff,1440px 49px #fff,186px 1569px #fff,
    320px 1853px #fff,300px 539px #fff,1559px 509px #fff,1985px 1108px #fff,1588px 828px #fff,525px 1432px #fff,
    831px 363px #fff,141px 281px #fff,1319px 402px #fff,40px 456px #fff,1955px 478px #fff,1758px 818px #fff,
    1924px 688px #fff,1030px 953px #fff,1982px 210px #fff,917px 1401px #fff,1051px 1837px #fff,1045px 463px #fff,
    1744px 573px #fff,529px 1530px #fff,542px 469px #fff,1982px 324px #fff,1902px 1422px #fff,1968px 782px #fff,
    1666px 1561px #fff,955px 304px #fff,323px 778px #fff,272px 443px #fff,485px 581px #fff,1353px 1058px #fff,
    1257px 131px #fff,434px 98px #fff,1587px 1953px #fff,1749px 68px #fff,1984px 839px #fff,1518px 183px #fff,
    1071px 855px #fff,1662px 1994px #fff,1111px 106px #fff,1954px 838px #fff; animation: animStar 50s linear infinite;;animation:animStar 50s linear infinite}
  .starbg .st1:after{content:" ";position:absolute;top:2000px;width:1px;height:1px;background:transparent;box-shadow:
    501px 811px #fff,1450px 1324px #fff,1093px 1780px #fff,1469px 678px #fff,904px 741px #fff,1160px 781px #fff,
    1841px 1962px #fff,1630px 1667px #fff,1788px 676px #fff,367px 1734px #fff,1343px 156px #fff,1283px 1142px #fff,
    1062px 378px #fff,1395px 467px #fff,1017px 1891px #fff,137px 1114px #fff,1767px 1403px #fff,1543px 11px #fff,
    1078px 181px #fff,1189px 1574px #fff,1697px 1551px #fff,439px 472px #fff,1491px 677px #fff,1364px 599px #fff,
    34px 382px #fff,1221px 1584px #fff,1266px 1499px #fff,169px 1907px #fff,1219px 1125px #fff,659px 18px #fff,
    1731px 1959px #fff,332px 1216px #fff,1913px 788px #fff,80px 712px #fff,326px 1605px #fff,574px 1502px #fff,
    473px 1653px #fff,404px 975px #fff,322px 1797px #fff,425px 1321px #fff,1121px 1797px #fff,731px 647px #fff,
    891px 1584px #fff,1523px 109px #fff,1379px 244px #fff,865px 1064px #fff,493px 956px #fff,624px 1380px #fff,
    440px 619px #fff,1630px 767px #fff,955px 1196px #fff,62px 729px #fff,126px 946px #fff,1256px 896px #fff,
    1444px 256px #fff,661px 1628px #fff,1078px 1716px #fff,300px 737px #fff,1734px 413px #fff,1296px 129px #fff,
    1771px 1678px #fff,977px 1764px #fff,1879px 549px #fff,665px 1531px #fff,89px 701px #fff,1084px 1183px #fff,
    1597px 1576px #fff,1354px 1774px #fff,554px 1471px #fff,1469px 287px #fff,887px 106px #fff,1962px 766px #fff,
    638px 805px #fff,1651px 741px #fff,1517px 1826px #fff,24px 1152px #fff,507px 558px #fff,1262px 652px #fff,
    246px 1048px #fff,1077px 421px #fff,1866px 1847px #fff,1986px 1561px #fff,704px 632px #fff,1991px 1875px #fff,
    1227px 395px #fff,45px 1116px #fff,247px 786px #fff,890px 607px #fff,787px 1235px #fff,557px 524px #fff,
    1582px 1285px #fff,1725px 1366px #fff,952px 747px #fff,251px 458px #fff,1500px 1250px #fff,1999px 1734px #fff,
    1336px 1955px #fff,1705px 1464px #fff,728px 697px #fff,594px 510px #fff,1345px 1990px #fff,1919px 1803px #fff,
    1117px 966px #fff,1629px 97px #fff,1046px 1196px #fff,810px 1092px #fff,722px 976px #fff,406px 18px #fff,
    1665px 1860px #fff,1758px 1628px #fff,1183px 463px #fff,564px 239px #fff,13px 1767px #fff,1482px 1472px #fff,
    1700px 347px #fff,1362px 244px #fff,1141px 1708px #fff,22px 885px #fff,374px 1309px #fff,1034px 1037px #fff,
    1725px 1086px #fff,1343px 1921px #fff,596px 903px #fff,1061px 478px #fff,18px 1409px #fff,729px 1364px #fff,
    264px 911px #fff,677px 1442px #fff,123px 33px #fff,1303px 646px #fff,1945px 792px #fff,1305px 938px #fff,
    918px 1536px #fff,620px 948px #fff,183px 646px #fff,695px 687px #fff,881px 272px #fff,1521px 1212px #fff,
    1423px 1022px #fff,1545px 1271px #fff,1393px 348px #fff,685px 1910px #fff,1446px 856px #fff,73px 1201px #fff,
    736px 999px #fff,673px 796px #fff,469px 850px #fff,1912px 142px #fff,1278px 664px #fff,184px 1990px #fff,
    1173px 1312px #fff,782px 1879px #fff,323px 1035px #fff,611px 908px #fff,565px 1449px #fff,748px 1713px #fff,
    1047px 490px #fff,1040px 1872px #fff,1818px 1659px #fff,1806px 1327px #fff,386px 575px #fff,1550px 463px #fff,
    148px 687px #fff,651px 1683px #fff,1588px 1194px #fff,1831px 2px #fff,581px 876px #fff,1396px 1743px #fff,
    1212px 1810px #fff,421px 1920px #fff,658px 1461px #fff,1859px 1809px #fff,1456px 388px #fff,186px 1627px #fff,
    1528px 1145px #fff,171px 97px #fff,674px 1072px #fff,676px 1052px #fff,1165px 1131px #fff,1088px 781px #fff,
    1231px 948px #fff,330px 257px #fff,426px 1046px #fff,549px 652px #fff,1338px 74px #fff,1749px 364px #fff,
    931px 369px #fff,383px 1428px #fff,1558px 389px #fff,927px 133px #fff,234px 1888px #fff,1785px 1617px #fff,
    556px 643px #fff,401px 275px #fff,406px 1644px #fff,1253px 1852px #fff,1599px 883px #fff,744px 1721px #fff,
    524px 1297px #fff,1226px 1177px #fff,1679px 55px #fff,874px 1811px #fff,838px 790px #fff,1241px 430px #fff,
    1676px 652px #fff,1191px 568px #fff,53px 1990px #fff,1163px 237px #fff,61px 223px #fff,592px 456px #fff,
    1844px 271px #fff,1324px 1488px #fff,1373px 717px #fff,1822px 709px #fff,1464px 941px #fff,1445px 1118px #fff,
    991px 1414px #fff,1964px 1076px #fff,108px 172px #fff,641px 1722px #fff,1539px 427px #fff,1697px 45px #fff,
    1301px 1353px #fff,1060px 329px #fff,967px 1396px #fff,493px 301px #fff,1228px 1406px #fff,1211px 1653px #fff,
    444px 1822px #fff,1746px 353px #fff,1449px 381px #fff,671px 887px #fff,650px 138px #fff,30px 1839px #fff,
    1094px 1405px #fff,273px 796px #fff,1618px 1964px #fff,1045px 1849px #fff,1472px 1155px #fff,1529px 1312px #fff,
    728px 448px #fff,44px 1908px #fff,691px 818px #fff,254px 293px #fff,1981px 1133px #fff,1307px 375px #fff,
    196px 316px #fff,1241px 1975px #fff,1138px 1706px #fff,1769px 463px #fff,1768px 1428px #fff,1730px 590px #fff,
    1780px 523px #fff,1862px 1526px #fff,1613px 909px #fff,1266px 1781px #fff,470px 352px #fff,699px 1682px #fff,
    1002px 614px #fff,1209px 133px #fff,1842px 518px #fff,1422px 1836px #fff,1720px 1901px #fff,470px 1788px #fff,
    1355px 1387px #fff,146px 1162px #fff,933px 80px #fff,681px 1063px #fff,313px 1341px #fff,740px 1498px #fff,
    168px 1014px #fff,345px 1355px #fff,1498px 1562px #fff,1626px 1358px #fff,890px 403px #fff,663px 562px #fff,
    1481px 168px #fff,22px 719px #fff,774px 1041px #fff,1899px 829px #fff,430px 158px #fff,430px 361px #fff,
    1592px 1334px #fff,224px 323px #fff,1639px 1131px #fff,7px 271px #fff,1646px 1514px #fff,1605px 1444px #fff,
    1820px 1665px #fff,1549px 1641px #fff,1609px 1377px #fff,486px 1098px #fff,229px 613px #fff,542px 1694px #fff,
    318px 256px #fff,1861px 918px #fff,889px 892px #fff,442px 1524px #fff,19px 422px #fff,1935px 1908px #fff,
    828px 109px #fff,862px 1248px #fff,1275px 560px #fff,906px 63px #fff,337px 1605px #fff,1691px 918px #fff,
    1414px 679px #fff,1726px 749px #fff,1540px 1149px #fff,1337px 1466px #fff,446px 430px #fff,676px 1616px #fff,
    840px 326px #fff,976px 977px #fff,1840px 642px #fff,1273px 804px #fff,1071px 928px #fff,1292px 1675px #fff,
    29px 1148px #fff,1585px 135px #fff,1007px 563px #fff,1035px 78px #fff,1174px 574px #fff,120px 1304px #fff,
    845px 1292px #fff,861px 540px #fff,234px 232px #fff,1940px 1367px #fff,759px 639px #fff,1775px 1381px #fff,
    906px 372px #fff,1104px 1165px #fff,1524px 911px #fff,1882px 330px #fff,1389px 700px #fff,300px 1629px #fff,
    220px 1614px #fff,563px 140px #fff,1611px 1586px #fff,793px 1316px #fff,325px 1070px #fff,1722px 1462px #fff,
    1406px 1120px #fff,1169px 1768px #fff,1956px 1053px #fff,959px 1587px #fff,585px 1566px #fff,370px 204px #fff,
    1606px 1416px #fff,443px 1606px #fff,1499px 1102px #fff,1943px 105px #fff,1121px 1594px #fff,1512px 32px #fff,
    871px 1425px #fff,433px 100px #fff,294px 1471px #fff,1688px 1755px #fff,1666px 591px #fff,1034px 300px #fff,
    734px 1178px #fff,1342px 313px #fff,1616px 1590px #fff,1763px 1472px #fff,632px 1935px #fff,1708px 872px #fff,
    1871px 915px #fff,1829px 1020px #fff,1599px 578px #fff,42px 585px #fff,1163px 1382px #fff,1744px 1272px #fff,
    984px 1426px #fff,1786px 1584px #fff,1813px 379px #fff,1867px 1127px #fff,97px 567px #fff,626px 988px #fff,
    1178px 79px #fff,1703px 211px #fff,961px 1785px #fff,110px 975px #fff,953px 1941px #fff,1027px 1790px #fff,
    1665px 107px #fff,11px 964px #fff,1718px 1147px #fff,21px 1728px #fff,1358px 1922px #fff,872px 65px #fff,
    1191px 1635px #fff,762px 681px #fff,1519px 1033px #fff,906px 566px #fff,1074px 657px #fff,1093px 415px #fff,
    51px 198px #fff,1075px 1418px #fff,1547px 1070px #fff,225px 920px #fff,850px 1974px #fff,981px 595px #fff,
    1425px 131px #fff,460px 917px #fff,56px 495px #fff,714px 428px #fff,920px 493px #fff,470px 1521px #fff,
    532px 821px #fff,1905px 71px #fff,883px 1501px #fff,294px 196px #fff,381px 1999px #fff,332px 793px #fff,
    1246px 408px #fff,233px 149px #fff,315px 231px #fff,1594px 1302px #fff,696px 1585px #fff,791px 136px #fff,
    479px 199px #fff,1627px 1413px #fff,1824px 924px #fff,1631px 342px #fff,1251px 1151px #fff,284px 1781px #fff,
    497px 1052px #fff,204px 1161px #fff,646px 1499px #fff,1762px 558px #fff,854px 1833px #fff,883px 945px #fff,
    44px 982px #fff,1101px 834px #fff,515px 1748px #fff,1578px 1435px #fff,819px 1258px #fff,776px 670px #fff,
    115px 385px #fff,1478px 434px #fff,885px 20px #fff,192px 1513px #fff,78px 1129px #fff,1774px 1105px #fff,
    955px 1149px #fff,1817px 1929px #fff,1106px 1832px #fff,1107px 1997px #fff,94px 23px #fff,243px 982px #fff,
    43px 1972px #fff,1798px 673px #fff,1131px 1589px #fff,841px 14px #fff,826px 345px #fff,687px 56px #fff,
    1084px 32px #fff,1887px 1878px #fff,153px 526px #fff,1828px 253px #fff,1947px 1105px #fff,886px 700px #fff,
    1307px 1723px #fff,1274px 651px #fff,1530px 837px #fff,1699px 1637px #fff,1703px 1331px #fff,1929px 1557px #fff,
    1763px 737px #fff,1118px 1680px #fff,1545px 692px #fff,1462px 1092px #fff,208px 1667px #fff,1393px 859px #fff,
    186px 1794px #fff,351px 1199px #fff,642px 1995px #fff,1061px 1726px #fff,1708px 115px #fff,1233px 1305px #fff,
    637px 1786px #fff,1730px 603px #fff,75px 1240px #fff,1704px 1326px #fff,584px 346px #fff,438px 1554px #fff,
    561px 513px #fff,1382px 225px #fff,467px 1674px #fff,1403px 815px #fff,1546px 1835px #fff,127px 1119px #fff,
    276px 591px #fff,688px 1458px #fff,765px 646px #fff,474px 984px #fff,171px 361px #fff,94px 1480px #fff,
    1962px 1666px #fff,909px 1037px #fff,1725px 222px #fff,253px 1355px #fff,1892px 1901px #fff,275px 1847px #fff,
    28px 1184px #fff,1725px 1382px #fff,882px 647px #fff,1935px 1046px #fff,10px 344px #fff,292px 1328px #fff,
    127px 1352px #fff,752px 929px #fff,1589px 384px #fff,284px 1829px #fff,381px 820px #fff,1229px 1125px #fff,
    777px 429px #fff,1811px 1499px #fff,1573px 287px #fff,295px 756px #fff,389px 616px #fff,781px 41px #fff,
    1092px 333px #fff,794px 1588px #fff,386px 1847px #fff,1802px 710px #fff,662px 60px #fff,640px 264px #fff,
    463px 746px #fff,1859px 799px #fff,763px 37px #fff,639px 396px #fff,357px 1071px #fff,1190px 1430px #fff,
    1814px 257px #fff,1382px 235px #fff,606px 1304px #fff,1939px 1470px #fff,1124px 349px #fff,307px 1567px #fff,
    310px 1323px #fff,1145px 922px #fff,1196px 1922px #fff,1647px 544px #fff,788px 1337px #fff,257px 632px #fff,
    1413px 414px #fff,590px 620px #fff,582px 794px #fff,1702px 1481px #fff,1055px 53px #fff,157px 346px #fff,
    50px 1901px #fff,1038px 1369px #fff,796px 1941px #fff,215px 194px #fff,1567px 1538px #fff,367px 800px #fff,
    1044px 489px #fff,1109px 1712px #fff,524px 327px #fff,525px 1252px #fff,1475px 1240px #fff,529px 436px #fff,
    795px 834px #fff,122px 1371px #fff,79px 482px #fff,520px 1249px #fff,336px 1878px #fff,188px 944px #fff,
    325px 1259px #fff,1491px 1942px #fff,620px 1054px #fff,1606px 1153px #fff,1448px 502px #fff,53px 1381px #fff,
    107px 1670px #fff,1380px 618px #fff,967px 1557px #fff,1116px 1722px #fff,1174px 1044px #fff,1805px 717px #fff,
    663px 394px #fff,1848px 1007px #fff,389px 802px #fff,49px 392px #fff,1650px 852px #fff,1678px 1012px #fff,
    335px 1009px #fff,1818px 1631px #fff,1568px 742px #fff,1162px 1991px #fff,52px 1190px #fff,1401px 928px #fff,
    119px 1549px #fff,537px 1529px #fff,2px 1709px #fff,122px 387px #fff,543px 2px #fff,27px 1971px #fff,
    507px 1377px #fff,1362px 1080px #fff,1031px 1544px #fff,1631px 1174px #fff,1603px 312px #fff,1626px 1422px #fff,
    1430px 615px #fff,1958px 1431px #fff,1946px 1412px #fff,1848px 247px #fff,984px 1808px #fff,1396px 225px #fff,
    319px 717px #fff,1252px 875px #fff,1619px 156px #fff,951px 1971px #fff,386px 355px #fff,1406px 1151px #fff,
    273px 1538px #fff,844px 1570px #fff,947px 151px #fff,1363px 525px #fff,209px 307px #fff,1923px 1718px #fff,
    993px 1741px #fff,1513px 353px #fff,1353px 61px #fff,664px 352px #fff,1382px 359px #fff,1487px 1707px #fff,
    657px 1045px #fff,1107px 490px #fff,1834px 1176px #fff,837px 1438px #fff,1947px 448px #fff,1196px 333px #fff,
    151px 555px #fff,18px 992px #fff,458px 748px #fff,1801px 890px #fff,1093px 1012px #fff,315px 1101px #fff,
    194px 323px #fff,754px 292px #fff,1737px 7px #fff,40px 840px #fff,1170px 805px #fff,176px 1753px #fff,
    805px 1148px #fff,1578px 1271px #fff,367px 1494px #fff,363px 1111px #fff,1955px 243px #fff,1451px 1093px #fff,
    375px 617px #fff,1223px 720px #fff,1178px 13px #fff,1456px 865px #fff,1440px 49px #fff,186px 1569px #fff,
    320px 1853px #fff,300px 539px #fff,1559px 509px #fff,1985px 1108px #fff,1588px 828px #fff,525px 1432px #fff,
    831px 363px #fff,141px 281px #fff,1319px 402px #fff,40px 456px #fff,1955px 478px #fff,1758px 818px #fff,
    1924px 688px #fff,1030px 953px #fff,1982px 210px #fff,917px 1401px #fff,1051px 1837px #fff,1045px 463px #fff,
    1744px 573px #fff,529px 1530px #fff,542px 469px #fff,1982px 324px #fff,1902px 1422px #fff,1968px 782px #fff,
    1666px 1561px #fff,955px 304px #fff,323px 778px #fff,272px 443px #fff,485px 581px #fff,1353px 1058px #fff,
    1257px 131px #fff,434px 98px #fff,1587px 1953px #fff,1749px 68px #fff,1984px 839px #fff,1518px 183px #fff,
    1071px 855px #fff,1662px 1994px #fff,1111px 106px #fff,1954px 838px #fff; animation: animStar 50s linear infinite;}
  .starbg .st2{position:absolute;width:2px;height:2px;background:transparent;box-shadow:
    1925px 1320px #fff,693px 1778px #fff,1016px 711px #fff,1171px 563px #fff,661px 1919px #fff,1610px 44px #fff,
    1275px 140px #fff,1208px 1802px #fff,1473px 1587px #fff,11px 1117px #fff,853px 1757px #fff,1149px 937px #fff,
    1353px 428px #fff,270px 279px #fff,258px 1404px #fff,417px 1188px #fff,286px 561px #fff,393px 1765px #fff,
    147px 881px #fff,666px 1097px #fff,1425px 1278px #fff,806px 156px #fff,1252px 561px #fff,218px 52px #fff,
    1371px 1980px #fff,171px 745px #fff,1424px 89px #fff,137px 244px #fff,939px 1922px #fff,137px 1080px #fff,
    1757px 50px #fff,904px 536px #fff,1938px 1001px #fff,1172px 440px #fff,72px 1475px #fff,102px 121px #fff,
    804px 1671px #fff,1314px 270px #fff,440px 1341px #fff,1216px 511px #fff,1061px 1523px #fff,97px 274px #fff,
    704px 1318px #fff,52px 1872px #fff,1962px 296px #fff,111px 289px #fff,1157px 1236px #fff,1347px 1451px #fff,
    820px 286px #fff,1389px 1169px #fff,644px 841px #fff,1286px 522px #fff,955px 659px #fff,428px 1805px #fff,
    237px 557px #fff,1689px 1058px #fff,636px 1882px #fff,1349px 1664px #fff,1548px 432px #fff,1841px 504px #fff,
    302px 252px #fff,827px 1765px #fff,620px 123px #fff,207px 748px #fff,1454px 1234px #fff,1967px 1790px #fff,
    542px 33px #fff,742px 1214px #fff,255px 1402px #fff,74px 1772px #fff,699px 475px #fff,980px 1253px #fff,
    534px 1676px #fff,909px 202px #fff,1498px 1251px #fff,1796px 120px #fff,1409px 1263px #fff,1627px 995px #fff,
    969px 710px #fff,1674px 676px #fff,1832px 759px #fff,1623px 563px #fff,251px 1790px #fff,96px 1688px #fff,
    886px 239px #fff,778px 150px #fff,1767px 430px #fff,765px 1259px #fff,1189px 877px #fff,444px 1629px #fff,
    1560px 324px #fff,1952px 1097px #fff,712px 1173px #fff,541px 911px #fff,827px 1420px #fff,1233px 285px #fff,
    784px 546px #fff,645px 285px #fff,1273px 1255px #fff,1821px 174px #fff,221px 1795px #fff,1004px 456px #fff,
    1298px 941px #fff,274px 387px #fff,174px 376px #fff,1491px 258px #fff,1489px 1946px #fff,1134px 1382px #fff,
    1289px 1145px #fff,464px 358px #fff,1249px 1842px #fff,1665px 831px #fff,1982px 84px #fff,541px 774px #fff,
    1994px 523px #fff,762px 1644px #fff,1730px 867px #fff,1951px 1287px #fff,911px 1691px #fff,1454px 725px #fff,
    1287px 1940px #fff,70px 564px #fff,1980px 638px #fff,1674px 1774px #fff,1720px 116px #fff,1747px 182px #fff,
    1040px 450px #fff,1795px 375px #fff,857px 1471px #fff,1326px 1730px #fff,915px 274px #fff,1224px 358px #fff,
    1808px 60px #fff,43px 1870px #fff,1810px 1536px #fff,1564px 1719px #fff,731px 1388px #fff,1953px 1967px #fff,
    1744px 1119px #fff,794px 1384px #fff,959px 714px #fff,18px 1932px #fff,1358px 1437px #fff,355px 939px #fff,
    1355px 1648px #fff,608px 719px #fff,383px 758px #fff,1164px 1681px #fff,1045px 253px #fff,424px 1279px #fff,
    1899px 359px #fff,379px 488px #fff,214px 465px #fff,179px 905px #fff,830px 1993px #fff,448px 1077px #fff,
    1880px 1354px #fff,1973px 347px #fff,745px 1025px #fff,788px 1007px #fff,1377px 883px #fff,6px 290px #fff,
    1312px 407px #fff,1398px 622px #fff,1405px 339px #fff,1198px 1709px #fff,988px 1226px #fff,87px 1459px #fff,
    1113px 1698px #fff,997px 732px #fff,708px 331px #fff,1876px 1112px #fff,1729px 1797px #fff,719px 703px #fff,
    1295px 522px #fff,758px 1061px #fff,1309px 1014px #fff,1327px 1365px #fff,854px 1317px #fff,531px 1001px #fff,
    1751px 1040px #fff,1354px 190px #fff,800px 1538px #fff,88px 1455px #fff,668px 39px #fff,1379px 41px #fff,
    892px 524px #fff,54px 649px #fff,1289px 730px #fff,727px 488px #fff,181px 842px #fff,1230px 64px #fff,
    3px 857px #fff,292px 1201px #fff,1343px 673px #fff,1096px 1412px #fff,1520px 292px #fff,104px 1683px #fff,
    934px 1387px #fff,314px 739px #fff; animation: animStar 100s linear infinite;;animation:animStar 100s linear infinite}
  .starbg .st2:after{content:" ";position:absolute;top:2000px;width:2px;height:2px;background:transparent;box-shadow:
    1925px 1320px #fff,693px 1778px #fff,1016px 711px #fff,1171px 563px #fff,661px 1919px #fff,1610px 44px #fff,
    1275px 140px #fff,1208px 1802px #fff,1473px 1587px #fff,11px 1117px #fff,853px 1757px #fff,1149px 937px #fff,
    1353px 428px #fff,270px 279px #fff,258px 1404px #fff,417px 1188px #fff,286px 561px #fff,393px 1765px #fff,
    147px 881px #fff,666px 1097px #fff,1425px 1278px #fff,806px 156px #fff,1252px 561px #fff,218px 52px #fff,
    1371px 1980px #fff,171px 745px #fff,1424px 89px #fff,137px 244px #fff,939px 1922px #fff,137px 1080px #fff,
    1757px 50px #fff,904px 536px #fff,1938px 1001px #fff,1172px 440px #fff,72px 1475px #fff,102px 121px #fff,
    804px 1671px #fff,1314px 270px #fff,440px 1341px #fff,1216px 511px #fff,1061px 1523px #fff,97px 274px #fff,
    704px 1318px #fff,52px 1872px #fff,1962px 296px #fff,111px 289px #fff,1157px 1236px #fff,1347px 1451px #fff,
    820px 286px #fff,1389px 1169px #fff,644px 841px #fff,1286px 522px #fff,955px 659px #fff,428px 1805px #fff,
    237px 557px #fff,1689px 1058px #fff,636px 1882px #fff,1349px 1664px #fff,1548px 432px #fff,1841px 504px #fff,
    302px 252px #fff,827px 1765px #fff,620px 123px #fff,207px 748px #fff,1454px 1234px #fff,1967px 1790px #fff,
    542px 33px #fff,742px 1214px #fff,255px 1402px #fff,74px 1772px #fff,699px 475px #fff,980px 1253px #fff,
    534px 1676px #fff,909px 202px #fff,1498px 1251px #fff,1796px 120px #fff,1409px 1263px #fff,1627px 995px #fff,
    969px 710px #fff,1674px 676px #fff,1832px 759px #fff,1623px 563px #fff,251px 1790px #fff,96px 1688px #fff,
    886px 239px #fff,778px 150px #fff,1767px 430px #fff,765px 1259px #fff,1189px 877px #fff,444px 1629px #fff,
    1560px 324px #fff,1952px 1097px #fff,712px 1173px #fff,541px 911px #fff,827px 1420px #fff,1233px 285px #fff,
    784px 546px #fff,645px 285px #fff,1273px 1255px #fff,1821px 174px #fff,221px 1795px #fff,1004px 456px #fff,
    1298px 941px #fff,274px 387px #fff,174px 376px #fff,1491px 258px #fff,1489px 1946px #fff,1134px 1382px #fff,
    1289px 1145px #fff,464px 358px #fff,1249px 1842px #fff,1665px 831px #fff,1982px 84px #fff,541px 774px #fff,
    1994px 523px #fff,762px 1644px #fff,1730px 867px #fff,1951px 1287px #fff,911px 1691px #fff,1454px 725px #fff,
    1287px 1940px #fff,70px 564px #fff,1980px 638px #fff,1674px 1774px #fff,1720px 116px #fff,1747px 182px #fff,
    1040px 450px #fff,1795px 375px #fff,857px 1471px #fff,1326px 1730px #fff,915px 274px #fff,1224px 358px #fff,
    1808px 60px #fff,43px 1870px #fff,1810px 1536px #fff,1564px 1719px #fff,731px 1388px #fff,1953px 1967px #fff,
    1744px 1119px #fff,794px 1384px #fff,959px 714px #fff,18px 1932px #fff,1358px 1437px #fff,355px 939px #fff,
    1355px 1648px #fff,608px 719px #fff,383px 758px #fff,1164px 1681px #fff,1045px 253px #fff,424px 1279px #fff,
    1899px 359px #fff,379px 488px #fff,214px 465px #fff,179px 905px #fff,830px 1993px #fff,448px 1077px #fff,
    1880px 1354px #fff,1973px 347px #fff,745px 1025px #fff,788px 1007px #fff,1377px 883px #fff,6px 290px #fff,
    1312px 407px #fff,1398px 622px #fff,1405px 339px #fff,1198px 1709px #fff,988px 1226px #fff,87px 1459px #fff,
    1113px 1698px #fff,997px 732px #fff,708px 331px #fff,1876px 1112px #fff,1729px 1797px #fff,719px 703px #fff,
    1295px 522px #fff,758px 1061px #fff,1309px 1014px #fff,1327px 1365px #fff,854px 1317px #fff,531px 1001px #fff,
    1751px 1040px #fff,1354px 190px #fff,800px 1538px #fff,88px 1455px #fff,668px 39px #fff,1379px 41px #fff,
    892px 524px #fff,54px 649px #fff,1289px 730px #fff,727px 488px #fff,181px 842px #fff,1230px 64px #fff,
    3px 857px #fff,292px 1201px #fff,1343px 673px #fff,1096px 1412px #fff,1520px 292px #fff,104px 1683px #fff,
    934px 1387px #fff,314px 739px #fff; animation: animStar 100s linear infinite;}
  .starbg .st3{position:absolute;width:3px;height:3px;background:transparent;box-shadow:
    200px 981px #fff,1731px 521px #fff,132px 1039px #fff,1888px 1547px #fff,899px 1226px #fff,1887px 580px #fff,
    1548px 1092px #fff,1626px 689px #fff,254px 1072px #fff,1684px 1211px #fff,672px 1267px #fff,939px 668px #fff,
    1969px 645px #fff,1126px 983px #fff,457px 568px #fff,476px 876px #fff,829px 1896px #fff,1364px 1846px #fff,
    1507px 1120px #fff,936px 1948px #fff,1833px 832px #fff,1424px 285px #fff,1377px 1596px #fff,432px 153px #fff,
    1348px 1410px #fff,1529px 954px #fff,1102px 387px #fff,264px 297px #fff,811px 977px #fff,1931px 673px #fff,
    1734px 978px #fff,1772px 1567px #fff,1197px 1400px #fff,764px 282px #fff,1103px 822px #fff,872px 1803px #fff,
    1057px 1763px #fff,52px 1299px #fff,1312px 1236px #fff,235px 1082px #fff,299px 1086px #fff,1017px 1602px #fff,
    1950px 626px #fff,1306px 132px #fff,1358px 1618px #fff,1873px 1718px #fff,1447px 940px #fff,1888px 1195px #fff,
    1704px 1765px #fff,872px 1357px #fff,1555px 1120px #fff,250px 1415px #fff,450px 415px #fff,492px 901px #fff,
    170px 1641px #fff,56px 1129px #fff,627px 1514px #fff,1221px 500px #fff,324px 1895px #fff,1397px 1775px #fff,
    1966px 598px #fff,1550px 763px #fff,326px 1605px #fff,261px 969px #fff,890px 281px #fff,736px 544px #fff,
    589px 1262px #fff,1581px 368px #fff,1900px 1132px #fff,1914px 585px #fff,1864px 1517px #fff,241px 217px #fff,
    859px 787px #fff,996px 1729px #fff,741px 121px #fff,418px 414px #fff,142px 967px #fff,387px 896px #fff,
    703px 562px #fff,968px 1136px #fff,1682px 332px #fff,1287px 846px #fff,256px 1427px #fff,1885px 432px #fff,
    1739px 1458px #fff,345px 1769px #fff,1140px 1612px #fff,192px 1921px #fff,920px 471px #fff,834px 881px #fff,
    917px 1803px #fff,466px 1266px #fff,483px 1108px #fff,689px 986px #fff,1279px 786px #fff,458px 910px #fff,
    1250px 870px #fff,785px 1654px #fff,1543px 1757px #fff,287px 1272px #fff; animation: animStar 150s linear infinite;;animation:animStar 150s linear infinite}
  .starbg .st3:after{content:" ";position:absolute;top:2000px;width:3px;height:3px;background:transparent;box-shadow:
    200px 981px #fff,1731px 521px #fff,132px 1039px #fff,1888px 1547px #fff,899px 1226px #fff,1887px 580px #fff,
    1548px 1092px #fff,1626px 689px #fff,254px 1072px #fff,1684px 1211px #fff,672px 1267px #fff,939px 668px #fff,
    1969px 645px #fff,1126px 983px #fff,457px 568px #fff,476px 876px #fff,829px 1896px #fff,1364px 1846px #fff,
    1507px 1120px #fff,936px 1948px #fff,1833px 832px #fff,1424px 285px #fff,1377px 1596px #fff,432px 153px #fff,
    1348px 1410px #fff,1529px 954px #fff,1102px 387px #fff,264px 297px #fff,811px 977px #fff,1931px 673px #fff,
    1734px 978px #fff,1772px 1567px #fff,1197px 1400px #fff,764px 282px #fff,1103px 822px #fff,872px 1803px #fff,
    1057px 1763px #fff,52px 1299px #fff,1312px 1236px #fff,235px 1082px #fff,299px 1086px #fff,1017px 1602px #fff,
    1950px 626px #fff,1306px 132px #fff,1358px 1618px #fff,1873px 1718px #fff,1447px 940px #fff,1888px 1195px #fff,
    1704px 1765px #fff,872px 1357px #fff,1555px 1120px #fff,250px 1415px #fff,450px 415px #fff,492px 901px #fff,
    170px 1641px #fff,56px 1129px #fff,627px 1514px #fff,1221px 500px #fff,324px 1895px #fff,1397px 1775px #fff,
    1966px 598px #fff,1550px 763px #fff,326px 1605px #fff,261px 969px #fff,890px 281px #fff,736px 544px #fff,
    589px 1262px #fff,1581px 368px #fff,1900px 1132px #fff,1914px 585px #fff,1864px 1517px #fff,241px 217px #fff,
    859px 787px #fff,996px 1729px #fff,741px 121px #fff,418px 414px #fff,142px 967px #fff,387px 896px #fff,
    703px 562px #fff,968px 1136px #fff,1682px 332px #fff,1287px 846px #fff,256px 1427px #fff,1885px 432px #fff,
    1739px 1458px #fff,345px 1769px #fff,1140px 1612px #fff,192px 1921px #fff,920px 471px #fff,834px 881px #fff,
    917px 1803px #fff,466px 1266px #fff,483px 1108px #fff,689px 986px #fff,1279px 786px #fff,458px 910px #fff,
    1250px 870px #fff,785px 1654px #fff,1543px 1757px #fff,287px 1272px #fff; animation: animStar 150s linear infinite;}
  @keyframes animStar{from{transform:translateY(0px)}to{transform:translateY(-2000px)}}
  @media(prefers-reduced-motion:reduce){.starbg,.starbg div{animation:none}}
@media(max-width:600px){.nav .links a{margin-left:12px}}
"""
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>%s</title><meta name="description" content="%s">'
            '<link rel="canonical" href="%s">'
            '<meta property="og:type" content="website"><meta property="og:title" content="%s">'
            '<meta property="og:description" content="%s"><meta property="og:url" content="%s">'
            '<meta property="og:image" content="%s/logo_icon.png">'
            '<style>%s</style></head><body><div class="starbg"><div class="st1"></div><div class="st2"></div><div class="st3"></div></div>%s<div class="wrap">%s</div>%s</body></html>'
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
        '<h2><img src="/a2/svg/trend_up.svg" width="20" height="20" alt="" style="vertical-align:-4px"> 24小时涨幅榜</h2>%s<h2><img src="/a2/svg/trend_down.svg" width="20" height="20" alt="" style="vertical-align:-4px"> 24小时跌幅榜</h2>%s<h2><img src="/a2/svg/listings.svg" width="20" height="20" alt="" style="vertical-align:-4px"> 挂单量榜</h2>%s'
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

# ---- 游戏资讯聚合 (/news): 抓取 RSS 源 (游戏媒体 + wewe-rss 公众号), 15分钟内存缓存 ----
NEWS_FEEDS_PATH = os.path.join(WS, "news_feeds.json")
NEWS_DEFAULT_FEEDS = [
    ["机核网", "https://www.gcores.com/rss"],
    ["触乐", "https://www.chuapp.com/feed"],
    ["17173", "https://news.17173.com/rss/news.xml"],
    ["Eurogamer", "https://www.eurogamer.net/feed"],
    ["MMORPG.com", "https://mmorpg.com/rss"],
    ["Massively OP", "https://massivelyop.com/feed/"],
]
_news_cache = {"ts": 0.0, "items": []}
_news_lock = threading.Lock()

def _news_load_feeds():
    """源列表: /opt/th/news_feeds.json 存在则用之 (可加公众号 wewe-rss 源), 否则默认媒体源"""
    try:
        with open(NEWS_FEEDS_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
        lst = [[str(x[0]), str(x[1])] for x in d.get("feeds", []) if isinstance(x, (list, tuple)) and len(x) >= 2]
        if lst:
            return lst
    except Exception:
        pass
    return list(NEWS_DEFAULT_FEEDS)

def _news_parse_date(s):
    if not s:
        return 0
    s = s.strip()
    try:
        from email.utils import parsedate_to_datetime
        return int(parsedate_to_datetime(s).timestamp())
    except Exception:
        pass
    try:
        return int(datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except Exception:
        return 0

def _news_strip_html(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", s).strip()

def _news_fetch_one(name, url):
    import xml.etree.ElementTree as ET
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; Aion2TradeBot/1.0)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read(3000000)
    root = ET.fromstring(raw)
    items = []
    nodes = []
    ch = root.find("channel")
    if ch is not None:
        nodes = ch.findall("item")
    else:
        nodes = [x for x in root.iter() if x.tag.split("}")[-1] == "entry"]
    for it in nodes:
        g = lambda *tags: next((it.findtext(t) or "" for t in tags if it.findtext(t)), "")
        t = (it.findtext("title") or "").strip()
        l = (it.findtext("link") or "").strip()
        if not l:
            lk = it.find("{http://www.w3.org/2005/Atom}link")
            if lk is not None:
                l = lk.get("href") or ""
        d = it.findtext("description") or it.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") \
            or it.findtext("{http://www.w3.org/2005/Atom}summary") or it.findtext("{http://www.w3.org/2005/Atom}content") or ""
        ts = _news_parse_date(it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date")
                              or it.findtext("{http://www.w3.org/2005/Atom}published")
                              or it.findtext("{http://www.w3.org/2005/Atom}updated"))
        img = ""
        enc = it.find("enclosure")
        if enc is not None and (enc.get("type") or "").startswith("image"):
            img = enc.get("url") or ""
        if not img:
            for e in it.iter():
                if e.tag.split("}")[-1] in ("thumbnail", "content") and e.get("url"):
                    img = e.get("url")
                    break
        if not img:
            mm = re.search(r'<img[^>]+src="(https?://[^"]+)"', d)
            img = mm.group(1) if mm else ""
        aid = ""
        if t and l and "werss.aion2trade.asia" in url:
            aid = (it.findtext("id") or "").strip()
        if t and l:
            items.append({"title": t, "link": l, "desc": _news_strip_html(d)[:160], "img": img, "ts": ts, "src": name, "aid": aid})
    return items

def _news_items():
    with _news_lock:
        if _news_cache["items"] and time.time() - _news_cache["ts"] < 900:
            return _news_cache["items"]
    out = []
    feeds = _news_load_feeds()
    try:
        import concurrent.futures as _cf
        with _cf.ThreadPoolExecutor(max_workers=min(8, len(feeds) or 1)) as ex:
            futs = [ex.submit(_news_fetch_one, n, u) for n, u in feeds]
            for fu in _cf.as_completed(futs):
                try:
                    out += fu.result()
                except Exception:
                    pass
    except Exception:
        for n, u in feeds:
            try:
                out += _news_fetch_one(n, u)
            except Exception:
                pass
    out = [x for x in out if x["ts"] >= time.time() - 86400 * 30]
    out.sort(key=lambda x: -x["ts"])
    out = out[:60]
    with _news_lock:
        _news_cache["ts"] = time.time()
        _news_cache["items"] = out
    return out

# ---- 遊戲資訊自動推送站內通知 (每15分鐘檢查一次; 首輪建立基準不發通知) ----
NEWS_SEEN_PATH = os.path.join(DST, "news_seen.json")

def _news_key(x):
    return str(x.get("aid") or x.get("link") or x.get("title") or "")

def _news_seen_load():
    try:
        with open(NEWS_SEEN_PATH, "r", encoding="utf-8") as f:
            d = json.load(f)
        return set(d) if isinstance(d, list) else None
    except Exception:
        return None   # None = 首輪, 只建基準不推送

def _news_seen_save(s):
    try:
        json.dump(sorted(s)[-2000:], open(NEWS_SEEN_PATH, "w", encoding="utf-8"))
    except Exception:
        pass

def _news_push_loop():
    while True:
        time.sleep(900)
        try:
            items = _news_items()
        except Exception:
            continue
        seen = _news_seen_load()
        cur = {_news_key(x) for x in items if _news_key(x)}
        if seen is None:
            _news_seen_save(cur)
            continue
        fresh = [x for x in items if _news_key(x) and _news_key(x) not in seen]
        if not fresh:
            continue
        fresh.sort(key=lambda x: -x["ts"])
        fresh = fresh[:10]   # 一輪最多推 10 條, 防暴量
        with _notify_lock:
            base = int(time.time() * 1000)
            for i, x in enumerate(fresh):
                ts_x = x.get("ts") or time.time()
                aid = str(x.get("aid") or "")
                NOTIFY["items"].insert(0, {"id": base + i,
                                           "title": ("📰 " + str(x.get("title", "")))[:60],
                                           "text": (str(x.get("desc", "")) or ("來源：" + str(x.get("src", ""))))[:300],
                                           "ts": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts_x)),
                                           "url": ("/news/a/" + aid) if aid else str(x.get("link") or "")})
            NOTIFY["items"] = NOTIFY["items"][:50]
            _notify_save()
            _notify_broadcast()
        seen |= cur
        _news_seen_save(seen)

def _ssr_news():
    hit = _ssr_get("/news", 600)
    if hit is not None:
        return 200, hit
    items = _news_items()
    cards = []
    for it in items:
        ts_s = time.strftime("%Y-%m-%d %H:%M", time.localtime(it["ts"])) if it["ts"] else ""
        if it["img"]:
            thumb = '<img src="%s" loading="lazy" alt="" referrerpolicy="no-referrer">' % _esc(it["img"])
        else:
            thumb = '<div class="noidx">📰</div>'
        desc = ('<div class="nd">%s</div>' % _esc(it["desc"])) if it["desc"] else ""
        href = ("/news/a/" + it["aid"]) if it.get("aid") else it["link"]
        ext = "" if it.get("aid") else ' target="_blank" rel="noopener"'
        cards.append('<a class="ncard" href="%s"%s>%s<div class="ncbody">'
                     '<div class="nt">%s</div>%s'
                     '<div class="nm"><span class="nsrc">%s</span>%s</div></div></a>'
                     % (_esc(href), ext, thumb, _esc(it["title"]), desc, _esc(it["src"]), _esc(ts_s)))
    body = ('<div class="crumb"><a href="/">首页</a> &raquo; 游戏资讯</div>'
            '<h1>游戏资讯</h1><div class="mut">AION2 公众号最新文章 · 每15分钟更新 · 点击文章即可在本站阅读</div>')
    if cards:
        body += ('<style>'
                 '.nlist{display:flex;flex-direction:column;gap:10px;margin-top:14px}'
                 '.ncard{display:flex;gap:12px;background:#121a30;border:1px solid #1d2742;border-radius:10px;padding:10px;color:#dfe6f5}'
                 '.ncard:hover{border-color:#3b5998;text-decoration:none}'
                 '.ncard img{width:120px;height:76px;object-fit:cover;border-radius:8px;flex:none;background:#0b1020}'
                 '.ncbody{min-width:0}'
                 '.ncard .nt{font-weight:600;color:#fff;line-height:1.5}'
                 '.ncard .nd{color:#8494b5;font-size:12px;margin-top:4px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}'
                 '.ncard .nm{color:#5d6c8c;font-size:11px;margin-top:6px}'
                 '.nsrc{display:inline-block;padding:1px 8px;border:1px solid #2a3558;border-radius:10px;color:#7fb0ff;font-size:11px;margin-right:8px}'
                 '.noidx{width:120px;height:76px;flex:none;display:flex;align-items:center;justify-content:center;background:#0b1020;border-radius:8px;font-size:26px}'
                 '@media(max-width:640px){.ncard img,.noidx{width:84px;height:60px}}'
                 '</style><div class="nlist">%s</div>' % "".join(cards))
    else:
        body += '<div class="card mut">暂时没抓到资讯 (源可能都在冷却), 请稍后再来。</div>'
    full = _ssr_page(
        "游戏资讯 - Aion2交易行行情",
        "AION2 公众号最新文章聚合, 每15分钟更新。",
        SITE_HOST + "/news", body)
    data = full.encode("utf-8")
    _ssr_put("/news", data)
    return 200, data

def _ssr_news_article(aid):
    """微信公號文章站內閱讀頁: 從 WeRSS 取正文, 渲染成暗色主題頁面"""
    ck = "/news/a/" + aid
    hit = _ssr_get(ck, 600)
    if hit is not None:
        return 200, hit
    art = {}
    try:
        req = urllib.request.Request(
            "https://werss.aion2trade.asia/api/v1/wx/articles/%s?content=true" % urllib.parse.quote(aid, safe=""),
            headers={"User-Agent": "Mozilla/5.0 (compatible; Aion2TradeBot/1.0)"})
        js = json.loads(urllib.request.urlopen(req, timeout=15).read(3000000).decode("utf-8", "replace"))
        art = js.get("data") or {}
    except Exception:
        art = {}
    content = art.get("content_html") or art.get("content") or ""
    if isinstance(content, str) and content[:1] in ("{", "["):
        try:
            cj = json.loads(content)
            content = cj.get("content_html") or cj.get("content") or ""
        except Exception:
            content = ""
    if not isinstance(content, str):
        content = ""
    title = art.get("title") or "AION2 资讯"
    url = art.get("url") or ""
    pt = art.get("publish_time")
    ts_s = ""
    try:
        if isinstance(pt, (int, float)) and pt > 0:
            ts_s = time.strftime("%Y-%m-%d %H:%M", time.localtime(pt))
        elif isinstance(pt, str) and pt:
            ts_s = pt[:16]
    except Exception:
        ts_s = ""
    crumb = '<div class="crumb"><a href="/">首页</a> &raquo; <a href="/news">游戏资讯</a></div>'
    backbtn = ('<style>#artback{position:fixed;left:14px;bottom:14px;z-index:2400;padding:9px 16px;border-radius:22px;'
               'background:#141c2b;border:1px solid #2a3a55;color:#fff !important;font-size:13px;box-shadow:0 8px 24px rgba(0,0,0,.45)}'
               '#artback:hover{text-decoration:none;border-color:#3b5998}</style>'
               '<a id="artback" href="/news">← 返回资讯列表</a>')
    if art.get("title"):
        meta = " · ".join(x for x in ("AION2 公众号", ts_s) if x)
        body = backbtn + crumb + '<h1>%s</h1><div class="mut">%s</div>' % (_esc(title), _esc(meta))
        if content:
            c = content.replace("data-src=", "src=")
            c = re.sub(r"<img\s", '<img referrerpolicy="no-referrer" ', c)
            body += ('<style>'
                     '.artbody{background:#121a30;border:1px solid #1d2742;border-radius:12px;padding:18px 20px;margin-top:14px;font-size:15px;line-height:1.9;color:#dfe6f5;overflow-wrap:break-word}'
                     '.artbody img{max-width:100%%;height:auto;border-radius:6px;display:block;margin:10px auto}'
                     '.artbody section,.artbody p,.artbody span,.artbody li,.artbody strong{color:#dfe6f5 !important}'
                     '.artbody a{color:#7fb0ff}'
                     '.artbody blockquote{border-left:3px solid #2a3558;margin:10px 0;padding:4px 12px;color:#aab8d8}'
                     '</style><div class="artbody">%s</div>' % c)
        else:
            body += '<div class="card mut" style="margin-top:14px">正文抓取中, 请稍后刷新再看。</div>'
        if url:
            body += '<p style="margin-top:16px"><a href="%s" target="_blank" rel="noopener">查看原文 ↗</a>' \
                    '&nbsp;&nbsp;·&nbsp;&nbsp;<a href="/news">← 返回资讯列表</a></p>' % _esc(url)
        page_title = title + " - Aion2交易行行情"
        page_desc = ((art.get("description") or "")[:110]) or (title + " - AION2 公众号最新文章")
    else:
        body = backbtn + crumb + '<h1>文章不存在或已下架</h1>'
        if url:
            body += '<p><a href="%s" target="_blank" rel="noopener">到原文查看 ↗</a></p>' % _esc(url)
        page_title = "文章不存在 - Aion2交易行行情"
        page_desc = "AION2 公众号文章。"
    exitjs = ('<script>document.addEventListener("click",function(e){'
              'if(e.ctrlKey||e.metaKey||e.shiftKey||e.button!==0)return;'
              'var s="";try{s=String(window.getSelection()||"")}catch(x){}'
              'if(s.trim())return;'
              'if(e.target.closest("a,button,input,select,textarea,.artbody,h1,.crumb,.nav,footer"))return;'
              'location.href="/news";});</script>')
    body += exitjs
    full = _ssr_page(page_title, page_desc, SITE_HOST + ck, body)
    data = full.encode("utf-8")
    _ssr_put(ck, data)
    return 200, data

def _ssr_route(u, q):
    """SEO 二級頁面總路由: 回傳 (status, html_bytes); 不匹配回 404"""
    if u.path == "/rank":
        return _ssr_rank()
    if u.path == "/news":
        return _ssr_news()
    m = re.fullmatch(r"/news/a/([\w~\-]+)", u.path)
    if m:
        return _ssr_news_article(m.group(1))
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
    urls = ["/", "/rank", "/item", "/news", "/guide"]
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
# 國際服配方 (與臺/韓配方不同): 檔案不存在時 /api/data/*?srv=gl 回 404
DATA_CRAFT_GL = _load_data_json("data_craft_gl.json")
DATA_INHERIT_GL = _load_data_json("data_inherit_gl.json")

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

# ---- bnshive 代理 (calc.html 屬性收益計算器 自動填充用) ----
# 前端直連 aion-api.bnshive.com 會被 CORS 擋 (只回白名單 Origin 的 ACAO), 故由此代理。
# token 依 email 快取 (JWT 實際valid 30天, 这里缓存25天), 遇 401 自動重登重試一次。
_BH_API = "https://aion-api.bnshive.com"
_BH_HDRS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Origin": "https://aion2.bnshive.com",
    "Referer": "https://aion2.bnshive.com/",
    "Accept": "application/json, text/plain, */*",
}
_bh_tokens = {}  # email -> (token, 过期时间戳)
_bh_tlock = threading.Lock()
# 預設 bnshive 帳號: 頁面未帶 email/password 時使用 (可用環境變數覆寫)
_BH_DEF_EMAIL = os.environ.get("BH_EMAIL") or "328523550@qq.com"
_BH_DEF_PASS = os.environ.get("BH_PASSWORD") or "Sangsien1112"


def _bh_req(path, token=None, body=None):
    hdrs = dict(_BH_HDRS)
    if token:
        hdrs["Authorization"] = "Bearer " + token
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(_BH_API + path, data=data, headers=hdrs,
                                 method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def _bh_token(email, password, force=False):
    now = time.time()
    if not force:
        with _bh_tlock:
            rec = _bh_tokens.get(email)
            if rec and rec[1] > now:
                return rec[0]
    tok = (_bh_req("/auth/login", body={"email": email, "password": password}) or {}).get("token") or ""
    if not tok:
        raise RuntimeError("bnshive login no token")
    with _bh_tlock:
        _bh_tokens[email] = (tok, now + 25 * 86400)
    return tok


def _bh_get(path, email, password):
    """带 token 的 GET; 401 时清快取重登再重试一次"""
    tok = _bh_token(email, password)
    try:
        return _bh_req(path, token=tok)
    except urllib.error.HTTPError as e:
        if e.code != 401:
            raise
        with _bh_tlock:
            _bh_tokens.pop(email, None)
        return _bh_req(path, token=_bh_token(email, password, force=True))

# ---- 本地角色屬性 (封包采集, 取代 bnshive) ----
# 流程: probe 攔截 18742 全快照 / 18998 更新 → POST /api/chars/packet (原始封包) →
#       server 端 _chars_apply_packet 用 charstats_engine 疊成最終 statId→value → 存 charstats.json。
#       (離線批次: _tmp_seed_chars.py 解析 frames.bin → POST /api/chars/snapshot 直接給最終 dict。)
#       讀取時 charstats_engine 算出 bnshive 形 groupedStats。
# calc.html 先查本地庫 (本地 = NC 封包直接算出), 查不到再 fallback bnshive 代理。
# 本地庫只存原始 statId→value + 元資料; groupedStats 於讀取時即時重算 (引擎升級不留舊貨)。
try:
    import charstats_engine as _CSE
except Exception:
    _CSE = None
CHARS_PATH = os.path.join(DST, "charstats.json")
_chars_lock = threading.Lock()


def _load_chars():
    try:
        d = json.load(open(CHARS_PATH, encoding="utf-8-sig"))
        if isinstance(d, dict):
            return d
    except Exception:
        pass
    return {}


CHARSDB = _load_chars()


def _save_chars():
    try:
        tmp = CHARS_PATH + ".tmp"
        json.dump(CHARSDB, open(tmp, "w", encoding="utf-8"))
        os.replace(tmp, CHARS_PATH)
    except Exception:
        pass


def _chars_norm_stats(stats):
    """statId→value dict 正規化為 {int:int}; 失敗回傳 {}"""
    if not isinstance(stats, dict):
        return {}
    sd = {}
    for k, v in stats.items():
        try:
            sd[int(k)] = int(v)
        except Exception:
            try:
                sd[int(float(k))] = int(float(v))
            except Exception:
                pass
    return sd


def _chars_store(body):
    """存一筆快照。body: {name,serverId,charId,class,level,stats:{sid:val},maxHp,ts,actorId}。
    回傳 key 或 None (資料不足)。"""
    name = str(body.get("name") or "").strip()[:40]
    sid = str(body.get("serverId") or "").strip()[:10]
    cid = str(body.get("charId") or body.get("char_id") or "").strip()[:20]
    sd = _chars_norm_stats(body.get("stats"))
    if not name or not sd or _CSE is None:
        return None
    try:
        max_hp = int(body.get("maxHp")) if body.get("maxHp") is not None else None
    except Exception:
        max_hp = None
    try:
        lvl = int(body.get("level")) if body.get("level") is not None else None
    except Exception:
        lvl = None
    rec = {
        "name": name, "serverId": sid, "charId": cid,
        "class": str(body.get("class") or "")[:20] or None,
        "level": lvl, "stats": sd, "maxHp": max_hp,
        "actorId": body.get("actorId"),
        "ts": float(body.get("ts") or time.time()),
    }
    key = "%s|%s|%s" % (name, sid, cid)
    with _chars_lock:
        CHARSDB[key] = rec
        _save_chars()
    return key


def _chars_payload(rec):
    """rec → bnshive 形 stats payload (groupedStats 即時重算)。
    注意: JSON disk 往返會把 statId 鍵轉成字串, 引擎需要 int 鍵 → 餵入前先正規化。"""
    if _CSE is None or not rec:
        return None
    return _CSE.build_stats_payload(
        _chars_norm_stats(rec.get("stats")), name=rec.get("name"), server_id=rec.get("serverId"),
        char_id=rec.get("charId"), cls=rec.get("class"), level=rec.get("level"),
        max_hp=rec.get("maxHp"))


def _chars_find(server_id, char_id):
    """依 serverId+charId 找本地記錄 (扫描, 庫小)。"""
    with _chars_lock:
        for rec in CHARSDB.values():
            if str(rec.get("serverId")) == str(server_id) and str(rec.get("charId")) == str(char_id):
                return rec
    return None


def _chars_search(kw):
    """名稱模糊搜尋 (含子字串, 不分大小寫)。回傳 list[rec] 最多 20 筆, 新→舊。"""
    kw = (kw or "").strip().lower()
    if not kw:
        return []
    with _chars_lock:
        recs = [r for r in CHARSDB.values() if kw in str(r.get("name", "")).lower()]
    recs.sort(key=lambda r: r.get("ts") or 0, reverse=True)
    return recs[:20]


# --- probe 即時推封包: server 端 overlay -------------------------------------
# probe 轉發原始 18742/18998 → 這裡用引擎解析 → 疊成最終 statId→value 再入庫。
# session key = serverId|charName。18742 重設計算基底, 18998 增量覆蓋並學得 actorId。
# actorId 未知時先暫存不入庫 (避免 charId=0 髒記錄); probe 可帶 charId 後備以便僅快照也能入庫。
_chars_ov = {}


def _chars_apply_packet(server_id, char_name, opcode, body, char_id_fb, ts):
    """疊一封 charstats 封包。回傳 (key, nStats)。body 為原始 bytes (18742 含前置 00 00)。"""
    if _CSE is None or opcode not in (18742, 18998) or not isinstance(body, (bytes, bytearray)):
        return None, 0
    sid = str(server_id or "").strip()[:10]
    name = str(char_name or "").strip()[:40]
    if not name:
        return None, 0
    try:
        if opcode == 18742:
            stats, mh, aid = _CSE.parse_snapshot_body(bytes(body[2:]))
        else:
            stats, mh, aid = _CSE.parse_update_body(bytes(body))
    except Exception:
        return None, 0
    if not stats:
        return None, 0
    skey = "%s|%s" % (sid, name)
    out = None
    with _chars_lock:
        ov = _chars_ov.get(skey)
        if ov is None:
            ov = {"stats": {}, "actorId": None, "maxHp": None}
            _chars_ov[skey] = ov
        if opcode == 18742:
            ov["stats"] = dict(stats)            # 全快照重設計算基底
            if mh is not None:
                ov["maxHp"] = mh
        else:
            ov["stats"].update(stats)            # 更新增量覆蓋
            if aid is not None:
                ov["actorId"] = aid
            if mh is not None:
                ov["maxHp"] = mh
        cid = ov["actorId"] or (str(char_id_fb).strip() if char_id_fb else "")
        if cid:
            out = {"name": name, "serverId": sid, "charId": str(cid),
                   "stats": dict(ov["stats"]), "maxHp": ov["maxHp"],
                   "ts": ts or time.time(), "actorId": ov["actorId"]}
    if out is None:
        return None, 0
    key = _chars_store(out)
    return key, len(out["stats"])


# --- OCR 真值采集: ocr_stats.py 截遊戲面板 → 標籤+數值對 → POST /api/chars/ocr ---
# 遊戲面板显示的是最終真值 (bnshive/封包推算都偏低), OCR 直接讀回來當 ground truth。
# 存 ocrstats.json: {key: {name, serverId, ts, window, pairs:[{label,value,pct,cx,cy,conf}]}}
OCR_PATH = os.path.join(DST, "ocrstats.json")
_ocr_lock = threading.Lock()


def _ocr_load():
    try:
        d = json.load(open(OCR_PATH, encoding="utf-8-sig"))
        if isinstance(d, dict):
            return d
    except Exception:
        pass
    return {}


OCRDB = _ocr_load()

# 采集清單: 只留計算器會消費的屬性 (f13/f14/f17, l13, l13a/b/c, l14, l15, l17, l18, l21, l22, l23)。
# 簡體+繁體雙匹配, 與 calc.html 的 OCR_ALIAS_MAP/OCR_LABEL_MAP 對齊。其它標籤 (防御力/命中等) 不采。
_OCR_NEED = {
    "攻击力", "攻擊力",                                     # weaponfixingdamage (f13)
    "额外攻击力", "額外攻擊力",                             # fixingdamage (f13)
    # 1.4.20: 攻击力增加 (damageratio/f14) 移除 — 用戶手動輸入, 不採集不覆蓋                             # damageratio (f14)
    "最大攻击力", "最大攻擊力",                             # weapondamage (f17/l22)
    "最小攻击力", "最小攻擊力",                             # weaponmindamage (l22)
    "伤害增幅", "傷害增幅",                                 # amplifyalldamage (l13)
    "PVE伤害增幅", "PVE傷害增幅",                           # pveamplifydamage (l13)
    "首领伤害增幅", "首領傷害增幅",                         # bossnpcamplifydamage (l13)
    "前后方伤害增幅", "前後方傷害增幅",                     # amplifyfrontbackattack (l13a)
    "后方伤害增幅", "後方傷害增幅",                         # amplifybackattack (l13b)
    "前方伤害增幅", "前方傷害增幅",                         # amplifyfrontattack (l13c)
    "强击", "強擊",                                         # hardhit (l14)
    "暴击伤害增幅", "暴擊傷害增幅",                         # amplifycriticaldamage (l15)
    "多段打击", "多段打擊", "多段打击击中", "多段打擊擊中",   # additionalhitrate (l17)
    "多段打击中", "多段打擊中", "多段打击击", "多段打擊击",   # 1.4.18: OCR 掉字變體 (實測讀成「多段打撃中」)
    "完美",                                                  # perfect (l18)
    "武器伤害增幅", "武器傷害增幅", "武器伤害增幅基础", "武器傷害增幅基礎",  # amplifyweapondamage (l21)
    "PVE攻击力", "PVE攻擊力",                               # pveadddamage (l23)
    "首领攻击力", "首領攻擊力",                             # bossnpcadddamage (l23)
}


def _ocr_norm(s):
    """去空白/全角空白+[括號]+擊字variants (撃/擎→擊)+简繁canonical (擊強傷後領額→简體形)。
    1.4.19: 混排簡繁 (強击/暴擊伤害增幅) 統一成简體形, 與 calc.html bhNormLabel 一致。"""
    s = re.sub(r"[\s\u3000]", "", str(s or ""))
    s = re.sub(r"\[[^\]]*\]", "", s)
    return (s.replace("撃", "擊").replace("擎", "擊")
             .replace("擊", "击").replace("強", "强").replace("傷", "伤")
             .replace("後", "后").replace("領", "领").replace("額", "额"))


def _ocr_lev(a, b):
    """編輯距離 (長度差>1 直接返回 2 提前退出; 標籤都很短)。"""
    if abs(len(a) - len(b)) > 1:
        return 2
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (0 if ca == cb else 1)))
        prev = cur
    return prev[len(b)]


_OCR_NEED_NORM = None


def _ocr_fuzzy_need(nl):
    """1.4.19: 編輯距離≤1 模糊回退 — OCR 錯字/掉字 (幅→辐、掉字如「多段打击中」) 精確匹配失敗時,
    取最近 _OCR_NEED 條目; 回傳匹配條目或 None。只在精確匹配失敗時觸發。"""
    global _OCR_NEED_NORM
    if _OCR_NEED_NORM is None:
        _OCR_NEED_NORM = sorted({_ocr_norm(k) for k in _OCR_NEED})
    for k in _OCR_NEED_NORM:
        if _ocr_lev(nl, k) <= 1:
            return k
    return None


def _ocr_save_locked():
    """原子寫盤 (呼叫端需持有 _ocr_lock)。"""
    try:
        tmp = OCR_PATH + ".tmp"
        json.dump(OCRDB, open(tmp, "w", encoding="utf-8"))
        os.replace(tmp, OCR_PATH)
    except Exception:
        pass


def _ocr_store(body):
    """存一筆 OCR 快照。
    reset=true → 清空該角色記錄 (每次開始采集的會話邊界, 避免跨會話污染)。
    否則把本次 pairs 累加進已有記錄, 按 (標籤+數值+pct) 去重 —— 同一窗口重複掃描不會重複累計。
    只保留 _OCR_NEED 內的標籤。回傳 key 或 None。"""
    name = str(body.get("name") or "").strip()[:40]
    sid = str(body.get("serverId") or "").strip()[:10]
    key = name or ("ocr|%s" % (sid or "?"))
    reset = bool(body.get("reset"))
    pairs = body.get("pairs")
    has_pairs = isinstance(pairs, list) and bool(pairs)
    if reset and not has_pairs:
        with _ocr_lock:                      # 純 reset: 清空記錄
            OCRDB.pop(key, None)
            _ocr_save_locked()
        return key
    if not has_pairs:
        return None
    clean = []
    for p in pairs[:200]:
        try:
            lab = str(p.get("label") or "")[:40]
            nl = _ocr_norm(lab)
            if nl not in _OCR_NEED and not _ocr_fuzzy_need(nl):   # 只采計算器需要的屬性 (1.4.19: + 編輯距離≤1 模糊回退)
                continue
            val = float(p.get("value") or 0)
            pct = bool(p.get("pct"))
            if nl == "强击" and pct and val < 10:   # 1.4.19: 强击只取 ≥10% 的數值 (用戶指定, 防誤配雜訊)
                continue
            clean.append({"label": lab,
                          "value": val,
                          "pct": pct,
                          "cx": round(float(p.get("cx") or 0), 1),
                          "cy": round(float(p.get("cy") or 0), 1),
                          "conf": round(float(p.get("conf") or 0), 3)})
        except Exception:
            continue
    if not clean:
        return None
    with _ocr_lock:
        if reset:
            OCRDB.pop(key, None)             # reset+_pairs: 從空開始累加
        old = OCRDB.get(key) or {}
        seen, merged = set(), []
        for p in (old.get("pairs") or []) + clean:
            k = (_ocr_norm(p.get("label")), round(float(p.get("value") or 0), 2), bool(p.get("pct")))
            if k in seen:
                continue
            seen.add(k)
            merged.append(p)
        OCRDB[key] = {"name": name or None, "serverId": sid or None,
                      "window": str(body.get("window") or "")[:80],
                      "ts": float(body.get("ts") or time.time()), "pairs": merged}
        _ocr_save_locked()
    return key


def _ocr_delete_one(body):
    """1.4.21: 按索引刪除單條 OCR 識別 (前端識別錯誤點 ×)。
    新掃描只在尾部累加 pairs (去重不重排), 既有索引穩定。回傳 (key, 剩餘數) 或 (None, None)。"""
    name = str(body.get("name") or "").strip()[:40]
    sid = str(body.get("serverId") or "").strip()[:10]
    key = name or ("ocr|%s" % (sid or "?"))
    try:
        idx = int(body.get("deleteIndex"))
    except (TypeError, ValueError):
        return None, None
    with _ocr_lock:
        rec = OCRDB.get(key)
        pairs = (rec or {}).get("pairs") or []
        if rec is None or not (0 <= idx < len(pairs)):
            return None, None
        pairs.pop(idx)
        _ocr_save_locked()
        return key, len(pairs)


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
        # HEAD 請求: 只回標頭不寫 body (Google 抓取 sitemap 前會先 HEAD 預檢)
        head = self.command == "HEAD"
        # 大响应 (如 /api/jina 2MB+) 启用 gzip: 中文JSON压缩率约85%, 手机加载快很多
        if len(body) > 1024 and not head and "gzip" in (self.headers.get("Accept-Encoding") or ""):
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
        if not head:
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def _json(self, obj):
        self._send(200, "application/json; charset=utf-8", json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _ntf_stream(self):
        """SSE 實時通知流: 新通知秒級推送, 25 秒心跳防代理斷連; X-Accel-Buffering:no 防 nginx 緩衝"""
        import queue as _q
        q = _q.Queue(maxsize=8)
        self.protocol_version = "HTTP/1.1"
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        def _w(s):
            self.wfile.write(s.encode("utf-8"))
            self.wfile.flush()
        try:
            _w(": hb\n\n")
            with _ntf_streams_lock:
                _ntf_streams.append(q)
            _w("event: hello\ndata: {}\n\n")
            while True:
                try:
                    q.get(timeout=25)
                    _w("event: ntf\ndata: {}\n\n")
                except _q.Empty:
                    _w(": hb\n\n")
        except Exception:
            pass
        finally:
            with _ntf_streams_lock:
                try:
                    _ntf_streams.remove(q)
                except ValueError:
                    pass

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
            elif u.path in ("/api/lottery/draw", "/api/lottery/join"):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                usr = auth_user(str(body.get("token", "")))
                if not usr:
                    self._json({"ok": 0, "error": "auth"})
                else:
                    ok, res = _lot_join(usr)
                    self._json(dict(res, ok=1) if ok else {"ok": 0, "error": res})
            elif u.path == "/api/chars/snapshot":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                if _CSE is None:
                    self._json({"ok": 0, "error": "engine_unavailable"})
                else:
                    key = _chars_store(body)
                    if key:
                        self._json({"ok": 1, "key": key,
                                    "nStats": len(body.get("stats") or {})})
                    else:
                        self._json({"ok": 0, "error": "missing_name_or_stats"})
            elif u.path == "/api/chars/packet":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                if _CSE is None:
                    self._json({"ok": 0, "error": "engine_unavailable"})
                else:
                    try:
                        raw = base64.b64decode(body.get("bodyB64") or "")
                    except Exception:
                        raw = b""
                    try:
                        opcode = int(body.get("opcode") or 0)
                    except Exception:
                        opcode = 0
                    try:
                        ts = float(body.get("ts") or 0) or None
                    except Exception:
                        ts = None
                    key, nstats = _chars_apply_packet(
                        body.get("serverId"), body.get("charName"), opcode,
                        raw, body.get("charId"), ts)
                    if key:
                        self._json({"ok": 1, "key": key, "nStats": nstats})
                    else:
                        self._json({"ok": 0, "error": "not_stored", "nStats": nstats})
            elif u.path == "/api/chars/ocr":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                if body.get("clearAll"):
                    with _ocr_lock:                       # 清除数据: 清空所有角色 OCR 记录
                        _nc = len(OCRDB)
                        OCRDB.clear()
                        _ocr_save_locked()
                    self._json({"ok": 1, "cleared": _nc})
                elif body.get("deleteIndex") is not None:
                    # 1.4.21: 刪除單條識別 (前端 × 按鈕) — 按索引 pop
                    key, np = _ocr_delete_one(body)
                    self._json({"ok": 1, "key": key, "nPairs": np} if key is not None
                               else {"ok": 0, "error": "not_found"})
                else:
                    key = _ocr_store(body)
                    if key:
                        with _ocr_lock:
                            _np = len((OCRDB.get(key) or {}).get("pairs") or [])
                        self._json({"ok": 1, "key": key, "nPairs": _np})
                    else:
                        self._json({"ok": 0, "error": "missing_pairs"})
            elif u.path == "/api/bnshive/search":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                kw = str(body.get("keyword") or "").strip()
                email = str(body.get("email") or "").strip() or _BH_DEF_EMAIL
                pw = str(body.get("password") or "") or _BH_DEF_PASS
                if not kw:
                    self._json({"ok": 0, "error": "empty_keyword"})
                else:
                    tok = None
                    if email and pw:
                        try:
                            tok = _bh_token(email, pw)
                        except Exception:
                            tok = None  # 登入失敗也試無 token 搜尋
                    try:
                        d = _bh_req("/character/search?keyword=" + urllib.parse.quote(kw), token=tok)
                        res = []
                        for x in (d.get("results") or [])[:20]:
                            res.append({"name": x.get("characterName") or "",
                                        "serverId": x.get("serverId"),
                                        "server": x.get("serverName") or "",
                                        "class": x.get("className") or "",
                                        "level": x.get("characterLevel"),
                                        "charId": x.get("characterId") or ""})
                        self._json({"ok": 1, "results": res})
                    except urllib.error.HTTPError as e:
                        self._json({"ok": 0, "error": "search_http_%d" % e.code})
                    except Exception as e:
                        self._json({"ok": 0, "error": ("search: %s" % str(e))[:120]})
            elif u.path == "/api/bnshive/stats":
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n) or b"{}")
                email = str(body.get("email") or "").strip() or _BH_DEF_EMAIL
                pw = str(body.get("password") or "") or _BH_DEF_PASS
                sid = str(body.get("serverId") or "").strip()
                cid = str(body.get("characterId") or "").strip()
                if not (email and pw and sid and cid):
                    self._json({"ok": 0, "error": "missing_params"})
                elif not re.fullmatch(r"\d{1,6}", sid):
                    self._json({"ok": 0, "error": "bad_server"})
                else:
                    try:
                        d = _bh_get("/character/%s/%s/latest/stats-analysis"
                                    % (sid, urllib.parse.quote(cid, safe="")), email, pw)
                        keep = {k: d.get(k) for k in ("dataSeq", "capturedSeq", "computedStats", "factors", "groupedStats") if k in d}
                        self._json({"ok": 1, "stats": keep})
                    except urllib.error.HTTPError as e:
                        code = {401: "auth_failed", 403: "forbidden",
                                404: "char_not_found"}.get(e.code, "http_%d" % e.code)
                        self._json({"ok": 0, "error": code})
                    except Exception as e:
                        self._json({"ok": 0, "error": ("stats: %s" % str(e))[:120]})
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
                elif u.path == "/api/admin/notify":
                    op = str(body.get("op", "send"))
                    err = ""
                    with _notify_lock:
                        if op == "del":
                            nid = int(body.get("id") or 0)
                            NOTIFY["items"] = [x for x in NOTIFY["items"] if x.get("id") != nid]
                            _notify_save()
                        elif op == "clear":
                            NOTIFY["items"] = []
                            _notify_save()
                        else:
                            title = str(body.get("title", "")).strip()[:60]
                            text = str(body.get("text", "")).strip()[:600]
                            if not title:
                                err = "bad_title"
                            else:
                                NOTIFY["items"].insert(0, {"id": int(time.time() * 1000),
                                                           "title": title, "text": text,
                                                           "ts": time.strftime("%Y-%m-%d %H:%M:%S")})
                                NOTIFY["items"] = NOTIFY["items"][:50]
                                _notify_save()
                    _notify_broadcast()
                    self._json({"ok": 0, "error": err} if err else {"ok": 1, "items": _notify_list_locked()})
                elif u.path == "/api/admin/reload":
                    w = str(body.get("what", "all"))
                    if w in ("idx", "all"):
                        def _do_idx():
                            global IDX, IDX_KR, IDX_GL
                            t0 = time.time()
                            IDX = Index(IDX.path)
                            IDX_KR = Index(IDX_KR.path)
                            IDX_GL = Index(IDX_GL.path)
                            log("admin reload idx: %.1fs rows=%d (kr=%d gl=%d)"
                                % (time.time() - t0, IDX.total_rows, IDX_KR.total_rows, IDX_GL.total_rows))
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
                    if svc not in ("th-dashboard", "th-live", "th-live-kr", "th-live-gl"):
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
            elif u.path == "/calc":
                # 屬性收益計算器 (線上由 nginx 直接發靜檔, 此路由供本地 python 直測含 bnshive 代理)
                _c = open(os.path.join(WS, "calc.html"), "rb").read()
                self._send(200, "text/html; charset=utf-8", _c)
            elif u.path == "/snip":
                # 1.4.15 框選識別覆蓋層 (Tauri snip 視窗載入; nginx catch-all 轉進此路由)。
                # 每次請求現讀磁碟 — 改頁免重啟。
                _s = open(os.path.join(WS, "snip.html"), "rb").read()
                self._send(200, "text/html; charset=utf-8", _s)
            elif u.path == "/api/chars/search":
                # 本地角色搜尋 (封包采集庫)。calc.html 優先查此, 空結果才 fallback bnshive。
                kw = (q.get("keyword") or [""])[0]
                recs = _chars_search(kw)
                res = [{"name": r.get("name"), "serverId": r.get("serverId"),
                        "charId": r.get("charId"), "class": r.get("class"),
                        "level": r.get("level"), "ts": r.get("ts"), "source": "packet"}
                       for r in recs]
                self._json({"ok": 1, "results": res, "local": 1})
            elif u.path == "/api/chars/stats":
                # 本地角色 groupedStats (bnshive 形)。找不到回 not_found, 前端 fallback bnshive。
                sid = (q.get("serverId") or [""])[0]
                cid = (q.get("charId") or [""])[0]
                rec = _chars_find(sid, cid) if (sid or cid) else None
                if rec:
                    self._json({"ok": 1, "stats": _chars_payload(rec),
                                "source": "packet", "ts": rec.get("ts"),
                                "name": rec.get("name")})
                else:
                    self._json({"ok": 0, "error": "not_found"})
            elif u.path == "/api/chars/ocr":
                # OCR 真值快照。?name= 查單角; 無參數回全部。
                want = (q.get("name") or [""])[0].strip()
                with _ocr_lock:
                    if want:
                        rec = OCRDB.get(want)
                        if rec is None:
                            for k, v in OCRDB.items():
                                if want in k:
                                    rec = v
                                    break
                        self._json({"ok": 1, "rec": rec} if rec else {"ok": 0, "error": "not_found"})
                    else:
                        self._json({"ok": 1, "records": list(OCRDB.values())})
            elif u.path == "/api/visits":
                with _visits_lock:
                    base = {"ok": 1, "pv": VISITS["pv"], "uv": len(VISITS["ips"]), "online": len(ONLINE)}
                _vnow = time.time()
                # 三服交易行采集心跳 (臺服欄位 feed/feed_err 保留, 供舊前端與嵌入小工具 th_widget 相容)
                base["feed"], base["feed_err"] = _feed_of("live_status.json", _vnow, "tw")
                base["feed_kr"], base["feed_kr_err"] = _feed_of("live_status_kr.json", _vnow, "kr")
                base["feed_gl"], base["feed_gl_err"] = _feed_of("live_status_gl.json", _vnow, "gl")
                # 三服挂单通道状态: 探测/点击成功过且之后没失败 = 在线 (探测每30分钟一次, 失败立即转红)
                base["sales"], base["sales_info"] = _sales_of(_fb, _vnow)
                base["sales_kr"], base["sales_kr_info"] = _sales_of(_krs, _vnow)
                base["sales_gl"], base["sales_gl_info"] = _sales_of(_gls, _vnow)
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
                    _is_gl = (q.get("srv") or [""])[0] == "gl"
                    if u.path == "/api/data/craft":
                        _d = DATA_CRAFT_GL if _is_gl else DATA_CRAFT
                    else:
                        _d = DATA_INHERIT_GL if _is_gl else DATA_INHERIT
                    if _d is None:
                        _msg = "gl data missing" if _is_gl else "data file missing"
                        self._send(404 if _is_gl else 500, "application/json; charset=utf-8",
                                   ('{"ok":0,"error":"%s"}' % _msg).encode("utf-8"))
                    else:
                        self._json(_d)
            elif u.path == "/api/indices":
                self._json(IDX.indices())
                self._json(IDX.indices())
            elif u.path == "/api/kr/indices":
                self._json(IDX_KR.indices())
            elif u.path == "/api/kr/indexseries":
                self._json(IDX_KR.index_series(
                    int(q.get("server", ["70"])[0]),
                    q.get("tag", ["__ALL__"])[0],
                    float(q.get("hours", ["24"])[0]),
                    int(q.get("bucket", ["300"])[0])))
            elif u.path == "/api/gl/indices":
                self._json(IDX_GL.indices())
            elif u.path == "/api/gl/indexseries":
                self._json(IDX_GL.index_series(
                    int(q.get("server", ["70"])[0]),
                    q.get("tag", ["__ALL__"])[0],
                    float(q.get("hours", ["24"])[0]),
                    int(q.get("bucket", ["300"])[0])))
            elif u.path == "/api/craft":
                keys = [x for x in (q.get("keys") or [""])[0].split(",") if x][:80]
                raw = (q.get("sid") or [""])[0]
                sids = [x for x in raw.split(",") if x.strip().lstrip("-").isdigit()][:80]
                reg = (q.get("reg") or [""])[0]   # 前端區服切換(tw/kr/gl): 三服 sid 可能撞號, 显式区分
                # 韓服專屬 sid (19-21 新區, 臺服36區沒有) → 改用韓服索引, 韓/臺不混
                _kr_only = ({12019, 12020, 12021, 11019, 11020, 11021,
                             2019, 2020, 2021, 1019, 1020, 1021}
                            if sids else set())
                if reg == "gl":
                    self._json({"ok": 1, "prices": IDX_GL.craft(keys, sids)})
                elif reg == "kr" or (sids and all(int(x) in _kr_only for x in sids)):
                    self._json({"ok": 1, "prices": IDX_KR.craft(keys, sids)})
                else:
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
            elif u.path == "/api/kr/meta":
                _km = IDX_KR.meta()
                _km["markets"] = [{"id": s, "name": n} for s, n in KR_SERVERS]
                _km["regions"] = KR_REGIONS
                _km["xregions"] = KR_XREGIONS
                self._json(_km)
            elif u.path == "/api/gl/meta":
                # 國際服: 市場/區服由 gl_config.json 即時重讀 (探測後寫入即生效, 无需重启)
                _gc = _gl_load_cfg()
                _gm = IDX_GL.meta()
                _gm["markets"] = [{"id": s, "name": n} for s, n in _gl_servers(_gc)]
                _gm["regions"] = _gc.get("regions") or []
                _gm["xregions"] = _gc.get("xregions") or []
                _gm["majors"] = _gc.get("majors") or []   # 大區清單 (歐/亞/北美西/北美東/南美), 前端下拉分組順序
                _gm["world"] = {"ah": _gl_cfg_ints(_gc.get("world_ah"), GL_WORLD_AH),
                                "exch": _gl_cfg_ints(_gc.get("world_exch"), GL_WORLD_EXCH)}
                _gm["worlds"] = _gc.get("worlds") or []   # 20個世界sid明細 {sid,f,t,g}; 前端按大區切換世界按鈕用
                self._json(_gm)
            elif u.path == "/api/kr/series":
                key = q.get("key", [""])[0]
                sid = int(q.get("server", ["70"])[0])
                hours = float(q.get("hours", ["24"])[0])
                bucket = int(q.get("bucket", ["0"])[0])
                pts = IDX_KR.series(key, sid, hours)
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
            elif u.path == "/api/gl/series":
                key = q.get("key", [""])[0]
                sid = int(q.get("server", ["70"])[0])
                hours = float(q.get("hours", ["24"])[0])
                bucket = int(q.get("bucket", ["0"])[0])
                pts = IDX_GL.series(key, sid, hours)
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
            elif u.path == "/api/kr/sales":
                self._json(kr_sales(q.get("key", [""])[0], q.get("server", ["70"])[0]))
            elif u.path == "/api/gl/sales":
                self._json(gl_sales(q.get("key", [""])[0], q.get("server", ["70"])[0]))
            elif u.path in ("/api/low7", "/api/kr/low7", "/api/gl/low7"):
                # 應用版物品識別用: N 天最低價批次查詢 (key 可逗號分隔, 上限50個)
                _ix = (IDX_GL if u.path.startswith("/api/gl")
                       else IDX_KR if u.path.startswith("/api/kr") else IDX)
                keys = [k for k in q.get("key", [""])[0].split(",") if k][:50]
                sid = int(q.get("server", ["70"])[0])
                try:
                    days = float(q.get("days", ["7"])[0])
                except ValueError:
                    days = 7.0
                out = {}
                for k in keys:
                    try:
                        pts = _ix.series(k, sid, days * 24)
                    except Exception:
                        pts = []
                    if pts:
                        lo = min(pts, key=lambda r: r[1])
                        # n = 最新快照的 sale_count (当前挂单筆數); 舊版誤用 len(pts)=7天點數
                        last_n = pts[-1][2] if len(pts[-1]) > 2 else 0
                        out[k] = {"low": lo[1], "low_ts": lo[0],
                                  "cur": pts[-1][1], "cur_ts": pts[-1][0], "n": last_n}
                self._json({"days": days, "server": sid, "items": out})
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
            elif u.path == "/rank" or u.path == "/news" or u.path.startswith("/news/") or u.path == "/guide" or u.path == "/item" or u.path.startswith("/item/"):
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
                # 2026-12-27: 之前返回空字節, 改為讀盤上真實 ico (藍水晶品牌版)
                try:
                    _d = open(os.path.join(WS, "favicon.ico"), "rb").read()
                except OSError:
                    _d = b""
                self._send(200, "image/x-icon", _d)
            elif u.path == "/admin":
                _a = open(os.path.join(WS, "th_admin.html"), "rb").read()
                self._send(200, "text/html; charset=utf-8", _a)
            elif u.path == "/api/site":
                with _site_lock:
                    self._json(dict(SITE))
            elif u.path == "/api/notifications":
                self._json({"ok": 1, "items": _notify_list()})
            elif u.path == "/api/notifications/stream":
                self._ntf_stream()
            elif u.path == "/api/lottery/status":
                self._json(_lot_status(auth_user((q.get("token") or [""])[0])))
            elif u.path == "/api/ads":
                with _ads_lock:
                    self._json({"ok": 1, "ads": [{k: x[k] for k in ("id", "type", "pos", "title", "url", "media")}
                                                 for x in ADS if x["enabled"]]})
            elif u.path == "/api/tips":
                self._json(_tips_data())
            elif u.path == "/api/news":
                its = _news_items()[:15]
                self._json({"ok": 1, "items": [{"title": x["title"], "link": x["link"], "aid": x.get("aid", ""),
                                                "src": x["src"], "ts": int(x["ts"]), "img": x.get("img", "")} for x in its]})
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
                elif u.path == "/api/admin/notify":
                    self._json({"ok": 1, "items": _notify_list()})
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
    srv.daemon_threads = True    # SSE 長連接線程不阻礙進程退出/重啟
    srv.block_on_close = False
    if "--no-open" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(f"http://127.0.0.1:{PORT}/")).start()
    log(f"儀表板: http://127.0.0.1:{PORT}/   (Ctrl+C 關閉)")
    threading.Thread(target=_fb_probe_loop, daemon=True).start()
    threading.Thread(target=_kr_probe_loop, daemon=True).start()
    threading.Thread(target=_gl_probe_loop, daemon=True).start()
    threading.Thread(target=_news_push_loop, daemon=True).start()
    srv.serve_forever()