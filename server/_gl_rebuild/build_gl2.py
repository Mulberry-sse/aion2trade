# -*- coding: utf-8 -*-
"""GL 打造计算器重建 - 正式版 build_gl2.py
解析链: EN->候选 ∪ CN(s2twp)->候选; t=true 过滤; qr阵营; META; bak; 最小id
输出: data_craft_gl.json + data_inherit_gl.json + build2_report.txt
"""
import json, io, os, re, sys, html
from collections import defaultdict
import opencc
import openpyxl

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
R = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server"
G = R + r"\_gl_rebuild"
OUT = io.open(G + r"\build2_report.txt", "w", encoding="utf-8")
def P(*a):
    print(*a); OUT.write(" ".join(str(x) for x in a) + "\n")

cc = opencc.OpenCC("s2twp")
def s2t(s):
    return cc.convert(s) if s else s
def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())

# ---- 加载参考数据 ----
db = json.load(io.open(G + r"\db_names.json", encoding="utf-8"))          # id -> EN name
cache = json.load(io.open(G + r"\a2h_cache.json", encoding="utf-8"))      # id -> {name,kr,...}
bak = json.load(io.open(R + r"\data_craft_gl.json.bak", encoding="utf-8"))
tw = json.load(io.open(R + r"\data_craft.json", encoding="utf-8"))
twq = json.load(io.open(G + r"\tw_qr.json", encoding="utf-8"))            # id -> l/d (TW craft_qr)
names_full = json.load(io.open(G + r"\item_names_full.json", encoding="utf-8-sig"))  # id -> 繁體名
catalog = json.load(io.open(G + r"\item_catalog.json", encoding="utf-8")).get("items", {})  # id -> {n,g,t,c1,c2,...}
try:
    meta = json.load(io.open(os.path.expandvars(r"%TEMP%\glmeta.json"), encoding="utf-8"))
except Exception:
    meta = {"items": []}
mi = {str(it[0]): it for it in meta.get("items", [])}

bak_r = set(bak.get("craft_r", {}).keys())

# EN name -> ids
n2i = defaultdict(set)
for i, n in db.items():
    n2i[norm(html.unescape(n))].add(str(i))
for i, rec in cache.items():
    if rec.get("name"):
        n2i[norm(html.unescape(rec["name"]))].add(str(i))
for k, v in bak.get("craft_n", {}).items():
    n2i[norm(html.unescape(v))].add(str(k))
for k, v in tw.get("craft_n", {}).items():
    n2i[norm(html.unescape(v))].add(str(k))

# 繁體 CN name -> ids (item_names_full 反向)
cn2i = defaultdict(set)
for i, n in names_full.items():
    cn2i[str(n).strip()].add(str(i))

def t_of(i):
    c = catalog.get(i)
    return c.get("t") if c else None   # True / False / None(不在目录)

def resolve(en, cn, fac):
    """返回 (best_id|None, 候选集合, 歧义bool, 标志dict)"""
    cands = set(n2i.get(norm(en), set()))
    cn_t = s2t(cn).strip() if cn else ""
    cn_hit = cn2i.get(cn_t, set()) if cn_t else set()
    cands |= cn_hit
    flags = {"cn_only": False, "cn_mismatch": False, "all_not_tradable": False, "qr_conflict": False}
    if not cands:
        return None, cands, False, flags
    if not (n2i.get(norm(en))):
        flags["cn_only"] = True
    want = "l" if fac == "天族" else "d"
    # t=true 过滤: 只要有任一候选 t=True 就只保留 t=True
    trad = [i for i in cands if t_of(i) is True]
    if trad:
        cands = set(trad)
    elif all(t_of(i) is False for i in cands):
        flags["all_not_tradable"] = True
    def score(i):
        return (
            1 if twq.get(i) == want else 0,   # 阵营匹配
            1 if i in mi else 0,              # 在 GL META(当前有挂单)
            1 if i in bak_r else 0,           # 旧 GL 数据中用过
        )
    ranked = sorted(cands, key=lambda i: (-score(i)[0], -score(i)[1], -score(i)[2], int(i)))
    best = ranked[0]
    amb = len(ranked) > 1 and score(ranked[0]) == score(ranked[1])
    if twq.get(best) and twq.get(best) != want:
        flags["qr_conflict"] = True
    # CN 校验
    fn = names_full.get(best)
    if cn_t and fn and str(fn).strip() != cn_t:
        flags["cn_mismatch"] = True
    return best, cands, amb, flags

# ---- 解析表格 ----
wb = openpyxl.load_workbook(G + r"\recipes.xlsx", read_only=True, data_only=True)
ws = wb["材料明细"]
rows = list(ws.iter_rows(values_only=True))
data = rows[1:]

groups = defaultdict(list)
for r in data:
    if not r or not r[0]:
        continue
    fac, mode, tcn, bcn, mtype, mname, qty, men, ten = [str(x).strip() if x is not None else "" for x in r[:9]]
    base = "" if bcn in ("", "—", "-") else bcn
    groups[(fac, mode, ten, base)].append({
        "tcn": tcn, "mtype": mtype, "mname": mname, "men": men, "qty": qty,
    })

P("总组数(阵营,方式,目标EN,底装CN):", len(groups))
craft_groups = {k: v for k, v in groups.items() if k[1] == "制造"}
inh_groups = {k: v for k, v in groups.items() if k[1] == "继承打造"}
P("制造组:", len(craft_groups), " 继承组:", len(inh_groups))

# ---- 解析所有条目 ----
unresolved, ambiguous, not_trad, qr_conf, cn_mm, cn_only = [], [], [], [], [], []
target_ids = {}     # (fac,ten) -> tid
mat_names = {}      # id -> (en, cn) 用于 craft_n / cn_fix
def note(flags, fac, kind, en, cn, rid):
    if flags["all_not_tradable"]:
        not_trad.append((fac, kind, en, cn, rid))
    if flags["qr_conflict"]:
        qr_conf.append((fac, kind, en, cn, rid, twq.get(rid)))
    if flags["cn_mismatch"]:
        cn_mm.append((fac, kind, en, cn, rid, names_full.get(rid)))
    if flags["cn_only"]:
        cn_only.append((fac, kind, en, cn, rid))

# 目标解析(按组)
for (fac, mode, ten, base), mats in sorted(groups.items()):
    tcn = mats[0]["tcn"]
    tid, cands, amb, fl = resolve(ten, tcn, fac)
    if tid is None:
        unresolved.append((fac, mode, ten, tcn))
        continue
    note(fl, fac, "目标", ten, tcn, tid)
    if amb:
        ambiguous.append((fac, mode, ten, tcn, tid, sorted(cands)))
    key = (fac, ten)
    if key in target_ids and target_ids[key] != tid:
        P("  !! 同阵营同目标EN解析出不同id:", key, target_ids[key], "vs", tid)
    target_ids[key] = tid

# 材料解析(组内)
group_mats = {}   # groupkey -> {"base": id|None, "bq":1, "i": {id:qty}, "errs":[]}
for (fac, mode, ten, base), mats in sorted(groups.items()):
    tid = target_ids.get((fac, ten))
    if tid is None:
        continue
    st = {"base": None, "i": defaultdict(float), "errs": []}
    for m in mats:
        if m["mtype"] == "继承底装":
            if st["base"] is not None:
                st["errs"].append("多底装行: " + m["mname"])
                continue
            bid, cands, amb, fl = resolve(m["men"], m["mname"], fac)
            if bid is None:
                st["errs"].append("底装未解析: " + m["mname"] + " / " + m["men"])
            else:
                st["base"] = bid
                mat_names.setdefault(bid, (m["men"], m["mname"]))
                note(fl, fac, "底装", m["men"], m["mname"], bid)
                if amb:
                    ambiguous.append((fac, "底装", m["men"], m["mname"], bid, sorted(cands)))
        elif m["mtype"] in ("普通材料", "消耗装备"):
            if mode == "制造" and m["mtype"] == "继承底装":
                pass
            mid, cands, amb, fl = resolve(m["men"], m["mname"], fac)
            if mid is None:
                st["errs"].append("材料未解析: " + m["mname"] + " / " + m["men"])
            else:
                try:
                    qv = float(m["qty"]) if m["qty"] not in ("", None) else 1.0
                except ValueError:
                    qv = 1.0
                    st["errs"].append("qty异常: " + m["mname"] + "=" + str(m["qty"]))
                st["i"][mid] += int(qv) if qv == int(qv) else qv
                mat_names.setdefault(mid, (m["men"], m["mname"]))
                note(fl, fac, "材料", m["men"], m["mname"], mid)
                if amb:
                    ambiguous.append((fac, "材料", m["men"], m["mname"], mid, sorted(cands)))
        else:
            st["errs"].append("未知材料类型: " + str(m["mtype"]))
    if mode == "制造" and st["base"] is not None:
        st["errs"].append("制造组出现底装行")
    group_mats[(fac, mode, ten, base)] = st

# ---- 组装 craft_r / inherit_r ----
craft_r = {}
inherit_rec = {}   # tid -> {"rec": {...}, "vs": [...], "fac":, "ten":, "tcn":}
conflicts = []
for (fac, mode, ten, base), st in sorted(group_mats.items()):
    tid = target_ids[(fac, ten)]
    if mode == "制造":
        if tid in craft_r:
            conflicts.append(("craft", tid, fac, ten))
            continue
        craft_r[tid] = {"i": [[i, q] for i, q in sorted(st["i"].items())], "q": 1, "cp": 0, "c": 0, "gold": 0}
    else:
        rec = {"b": st["base"], "bq": 1, "i": [[i, q] for i, q in sorted(st["i"].items())], "g": 0, "q": 1}
        if tid not in inherit_rec:
            inherit_rec[tid] = {"rec": rec, "vs": [], "fac": fac, "ten": ten}
        else:
            # 多底装变体
            e = inherit_rec[tid]
            if e["rec"] == rec:
                pass  # 完全相同的重复, 跳过
            else:
                e["vs"].append(rec)
inherit_r = {}
multibase = []
for tid, e in inherit_rec.items():
    if e["vs"]:
        multibase.append((e["fac"], e["ten"], tid, e["rec"]["b"], [v["b"] for v in e["vs"]]))
    inherit_r[tid] = e["rec"]
    if e["vs"]:
        inherit_r[tid]["vs"] = e["vs"]

# ---- 元数据 ----
cn_fix, craft_n, craft_cat, craft_qr, craft_g, inherit_n = {}, {}, {}, {}, {}, {}
def trad_name(rid, cn):
    return str(names_full.get(rid) or (s2t(cn) if cn else "") or "").strip()
for rid, (en, cn) in mat_names.items():
    craft_n[rid] = en
    cn_fix[rid] = trad_name(rid, cn)
for (fac, ten), tid in target_ids.items():
    # 目标 EN/CN 名(从组里找)
    en, cn = "", ""
    for (f2, m2, t2, b2), mats in groups.items():
        if f2 == fac and t2 == ten:
            en, cn = ten, mats[0]["tcn"]
            break
    craft_n[tid] = en
    cn_fix[tid] = trad_name(tid, cn)
    cat = catalog.get(tid)
    if cat:
        craft_cat[tid] = cat.get("c1", "")
        craft_g[tid] = cat.get("g", "")
        inherit_n[tid] = [cat.get("n", trad_name(tid, cn)), cat.get("c1", ""), cat.get("c2", ""), cat.get("g", "")]
    else:
        craft_cat[tid] = ""
        craft_g[tid] = ""
        inherit_n[tid] = [trad_name(tid, cn), "", "", ""]
    want = "l" if fac == "天族" else "d"
    craft_qr[tid] = twq.get(tid) or want
    # 底装/材料的 qr 不设置(平面列表不需要)

# inherit_n 也要覆盖所有继承目标(上面已按 target_ids 全部设置) ✓

# ---- 校验报告 ----
P("\n==== 校验报告 ====")
P("craft_r 条目:", len(craft_r), " (期望166)")
P("inherit_r 条目:", len(inherit_r), " (期望284)  其中多底装:", len(multibase), " (期望28)")
P("vs 变体总数:", sum(len(v.get('vs', [])) for v in inherit_r.values()))
P("未解析:", len(unresolved))
for u in unresolved: P("   NOID", u)
P("歧义(前2名同分):", len(ambiguous))
for a in ambiguous[:50]: P("   AMB", a)
P("全候选t=false(不可交易):", len(not_trad))
for x in not_trad[:50]: P("   NOTRAD", x)
P("qr与阵营冲突:", len(qr_conf))
for x in qr_conf[:50]: P("   QRC", x)
P("CN不一致(表格CN vs 名称库):", len(cn_mm))
for x in cn_mm[:60]: P("   CNMM", x)
P("仅CN命中(EN未命中):", len(cn_only))
for x in cn_only[:30]: P("   CNONLY", x)
P("冲突(同tid重复):", len(conflicts))
for x in conflicts: P("   CONF", x)
P("\n多底装清单:")
for m in sorted(multibase): P("   MB", m)
P("\n目标不在目录(无分类/品质):", sum(1 for tid in set(target_ids.values()) if tid not in catalog))
for tid in sorted(set(target_ids.values())):
    if tid not in catalog:
        P("   NOCAT", tid, names_full.get(tid))
P("\n组内错误:")
nerr = 0
for k, st in sorted(group_mats.items()):
    if st["errs"]:
        nerr += 1
        P("   ERR", k, st["errs"])
P("错误组数:", nerr)

# ---- 抽查 ----
P("\n==== 抽查 ====")
def find_target(cn_sub):
    out = []
    for (fac, ten), tid in sorted(target_ids.items()):
        nm = trad_name(tid, "")
        if cn_sub in nm:
            out.append((fac, ten, tid, nm))
    return out
for probe_cn, expect in [("真龍王弓", "110430015"), ("黑龍王弓", "110430020"),
                          ("真龍王長劍", "110230015"), ("閃耀的應龍王弓", None), ("閃耀的夔龍王弓", None)]:
    hits = find_target(probe_cn)
    P(probe_cn, "->", hits if hits else "(未找到)")
    if expect:
        ok = any(h[2] == expect for h in hits)
        P("   期望", expect, "OK" if ok else "!! 不符")
# 達人鑽石耳環 l/d
hits = find_target("達人鑽石耳環")
P("達人鑽石耳環 ->", hits)

# ---- 写输出 ----
craft_out = {"craft_r": craft_r, "craft_n": craft_n, "craft_cat": craft_cat,
             "craft_qr": craft_qr, "craft_g": craft_g, "cn_fix": cn_fix, "name_fix": {}}
inh_out = {"inherit_r": inherit_r, "inherit_n": inherit_n}
for path, obj in [(R + r"\data_craft_gl.json", craft_out), (R + r"\data_inherit_gl.json", inh_out)]:
    with io.open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    P("写入", path, os.path.getsize(path), "bytes")

OUT.close()
print("(report: build2_report.txt)")