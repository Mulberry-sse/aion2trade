# -*- coding: utf-8 -*-
r"""國際服交易行即時記錄器 (獨立版 — 與台服/韓服采集器完全隔離, 互不干擾).

資料來源: 直接輪詢 api.g.nc.com (國際服 session JWT).
監控市場: 由 gl_config.json 配置 (探測確認區服結構後寫入; 與 dashboard 同源):
      {"servers": [[game_server_id, "名稱"], ...], ...}
輸出: th_out\price_history_gl_all.csv  (每輪全市場 summary 快照追加; 欄位與台服/韓服版一致)
      th_out\live_status_gl.json       (心跳/狀態, 供後台顯示國際服采集狀態)
Token: 依序找 gl_jwt.txt -> gl_token_new.txt (熱重載: 覆蓋檔案即續命, 同台服/韓服用法)
用法: python th_live_gl.py [基礎間隔秒,默认1800] [抖動秒,默认300]
環境變數: GL_TH_OUT=指定輸出目錄 (本機測試用); GL_ONCE=1 只跑一輪就退出 (測試用)
"""
import re, json, io, sys, os, csv, time, random, datetime, threading
import urllib.request, urllib.error
import concurrent.futures

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", line_buffering=True)

WS  = os.path.dirname(os.path.abspath(__file__))
DST = os.environ.get("GL_TH_OUT") or os.path.join(WS, "th_out")
os.makedirs(DST, exist_ok=True)
ALLHIST = os.path.join(DST, "price_history_gl_all.csv")
STATUS  = os.path.join(DST, "live_status_gl.json")
FIELDS  = ["fetched_at", "game_server_id", "game_item_key", "name", "min_unit_price", "sale_count"]
KEEP_DAYS = 7
INTERVAL = int(sys.argv[1]) if len(sys.argv) > 1 else 1800
JITTER   = int(sys.argv[2]) if len(sys.argv) > 2 else 300
WORKERS  = 8

def log(msg):
    line = f"[{datetime.datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        with open(os.path.join(DST, "th_live_gl.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass

# ---- 國際服市場清單 (gl_config.json; 探測確認區服結構後寫入, 覆盖檔案即生效无需重启) ----
CFG_PATH = os.path.join(WS, "gl_config.json")
def load_servers():
    try:
        with open(CFG_PATH, encoding="utf-8-sig") as f:
            c = json.load(f)
        out = []
        for ent in (c.get("servers") or []):
            try:
                out.append(int(ent[0] if isinstance(ent, (list, tuple)) else ent))
            except (TypeError, ValueError, IndexError):
                continue
        return out
    except (OSError, ValueError):
        return []

# ---- 名稱表 (與台服/韓服共用同一份物品名; 國際服物品key相同) ----
def load_names():
    names = {}
    for base in (WS, os.path.join(WS, "_archive", "data")):
        for fn in ("item_names_full.json", "key_names_override.json"):
            try:
                with open(os.path.join(base, fn), encoding="utf-8-sig") as f:
                    names.update(json.load(f))
            except (OSError, ValueError):
                pass
    return names
NAMES = load_names()

# ---- Token 熱重載 (同台服/韓服用法: 覆蓋檔案即換token) ----
TOKEN_CANDIDATES = [os.path.join(WS, "gl_jwt.txt"), os.path.join(WS, "gl_token_new.txt"),
                    r"C:\Users\Administrator\Desktop\TradeHouseProbe\gl_token_new.txt"]
_tok = {"path": None, "mtime": 0.0, "value": ""}
_tok_lock = threading.Lock()
def reload_token():
    with _tok_lock:
        return _reload_token_inner()
def _reload_token_inner():
    for p in TOKEN_CANDIDATES:
        try:
            mt = os.path.getmtime(p)
        except OSError:
            continue
        if _tok["path"] == p and mt <= _tok["mtime"]:
            return _tok["value"]
        with open(p, encoding="utf-8") as f:
            t = f.read().strip()
        if not t:
            continue
        if not t.upper().startswith("JWT "):
            t = "JWT " + t
        _tok.update(path=p, mtime=mt, value=t)
        log(f"token loaded: {p} (mtime={datetime.datetime.fromtimestamp(mt):%m-%d %H:%M})")
        return t
    return _tok["value"]

# ---- 網絡: 默认直連; 本機有Clash(127.0.0.1:7897)就走代理; 连接级失败自动互切 ----
_net = {"mode": "direct"}
def _proxy_alive():
    try:
        s = __import__("socket").create_connection(("127.0.0.1", 7897), timeout=0.5)
        s.close()
        return True
    except OSError:
        return False
if _proxy_alive():
    _net["mode"] = "proxy"
    log(" detected Clash proxy 127.0.0.1:7897 -> use proxy")
_openers = {
    "direct": urllib.request.build_opener(urllib.request.ProxyHandler({})),
    "proxy":  urllib.request.build_opener(urllib.request.ProxyHandler(
                  {"http": "http://127.0.0.1:7897", "https": "http://127.0.0.1:7897"})),
}
HDRS_BASE = {"Content-Type": "application/json", "Accept": "application/json",
             "Accept-Encoding": "identity", "User-Agent": "NCMop-gl/1.0 (th-live-gl)"}

def post(path, body_obj, tries=3):
    """POST JSON -> dict. 3325=token失效(重抓token覆盖); 连接失败自动切direct/proxy."""
    global _net
    body = json.dumps(body_obj).encode("utf-8")
    last = None
    for a in range(tries):
        tok = reload_token()
        if not tok:
            raise RuntimeError("no GL token file found")
        hdrs = dict(HDRS_BASE, Authorization=tok)
        rq = urllib.request.Request("https://api.g.nc.com" + path, data=body, headers=hdrs, method="POST")
        try:
            with _openers[_net["mode"]].open(rq, timeout=25) as r:
                return json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            txt = e.read().decode("utf-8", "replace")
            if '"error":3325' in txt or '"error": 3325' in txt:
                raise RuntimeError(f"3325 token expired ({path})") from None
            last = RuntimeError(f"HTTP {e.code}: {txt[:160]}")
        except (urllib.error.URLError, OSError) as e:
            last = e
            other = "proxy" if _net["mode"] == "direct" else "direct"
            if other == "proxy" and not _proxy_alive():
                break
            _net["mode"] = other
            log(f" net switch -> {other} ({type(e).__name__}: {str(e)[:80]})")
        time.sleep(2 + a * 3)
    raise last or RuntimeError("post failed")

def fetch_summary(sid):
    j = post("/trade/v1.0/sales/valid/summary/min_unit_price", {"game_server_id": sid})
    lst = j.get("list") or []
    return sid, [e for e in lst if isinstance(e, dict)]

# ---- CSV: 新建带BOM, 追加不读 (避免台服韩服版 _tail 已读的编码问题) ----
def ensure_csv():
    if not os.path.exists(ALLHIST):
        with open(ALLHIST, "w", newline="", encoding="utf-8-sig") as f:
            csv.DictWriter(f, fieldnames=FIELDS).writeheader()

_last_clean = 0.0
def cleanup_hist():
    global _last_clean
    if time.time() - _last_clean < 6 * 3600 or not os.path.exists(ALLHIST):
        return
    _last_clean = time.time()
    cutoff = (datetime.datetime.now() - datetime.timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
    tmp = ALLHIST + ".tmp"
    total = kept = 0
    with open(ALLHIST, encoding="utf-8-sig") as fi, \
         open(tmp, "w", newline="", encoding="utf-8-sig") as fo:
        r = csv.DictReader(fi)
        w = csv.DictWriter(fo, fieldnames=FIELDS)
        w.writeheader()
        for row in r:
            total += 1
            if str(row.get("fetched_at", "")) >= cutoff:
                w.writerow(row)
                kept += 1
    if kept == total:
        os.remove(tmp)
        return
    os.replace(tmp, ALLHIST)
    log(f"cleanup: {total} -> {kept} rows")

def write_status(cycle, ok_n, err_n, rows_n, err_msg=""):
    tmp = STATUS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"hb": time.time(), "cycle": cycle, "ok": ok_n, "err": err_n,
                   "rows": rows_n, "err_msg": err_msg[:300],
                   "net_mode": _net["mode"], "pid": os.getpid()}, f, ensure_ascii=False)
    os.replace(tmp, STATUS)

def run_cycle(cycle):
    cleanup_hist()
    ensure_csv()
    servers = load_servers()
    if not servers:
        write_status(cycle, 0, 0, 0, "gl_config.json 未配置市場清單")
        log("gl_config.json missing/empty — nothing to poll (write config, no restart needed)")
        return 0
    results, errors = {}, []
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        futs = {ex.submit(fetch_summary, sid): sid for sid in servers}
        for fu in concurrent.futures.as_completed(futs):
            sid = futs[fu]
            try:
                _, lst = fu.result()
                results[sid] = lst
            except Exception as e:
                errors.append(f"{sid}: {type(e).__name__}: {str(e)[:120]}")
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    all_rows, ok_n = [], 0
    for sid in servers:
        lst = results.get(sid)
        if lst is None:
            continue
        ok_n += 1
        for e in lst:
            k = str(e.get("game_item_key") or "")
            p = e.get("min_unit_price")
            if not k or p in (None, ""):
                continue
            all_rows.append({"fetched_at": now, "game_server_id": sid, "game_item_key": k,
                             "name": NAMES.get(k, ""), "min_unit_price": p,
                             "sale_count": e.get("sale_count", 0)})
    if all_rows:
        with open(ALLHIST, "a", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=FIELDS).writerows(all_rows)
    err_msg = "; ".join(errors[:5])
    if ok_n == 0:
        err_msg = err_msg or "all markets failed"
    write_status(cycle, ok_n, len(errors), len(all_rows), err_msg)
    log(f"cycle#{cycle} OK: {ok_n}/{len(servers)} markets, {len(all_rows)} rows"
        + (f", errors: {err_msg[:200]}" if errors else ""))
    return ok_n

cycle = 0
try:
    while True:
        cycle += 1
        t0 = INTERVAL + random.randint(0, JITTER) if cycle > 1 else 0
        if t0:
            time.sleep(t0)
        try:
            ok = run_cycle(cycle)
        except Exception as e:
            write_status(cycle, 0, len(load_servers()), 0, str(e)[:200])
            log(f"cycle#{cycle} FAILED: {type(e).__name__}: {e}")
        if os.environ.get("GL_ONCE"):
            break
except KeyboardInterrupt:
    log("stopped by user")