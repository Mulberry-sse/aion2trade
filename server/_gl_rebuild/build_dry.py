# -*- coding: utf-8 -*-
"""GL crafting calculator rebuild - DRY RUN with diagnostics."""
import json, io, os, re, sys, html
from collections import defaultdict
import opencc
import openpyxl

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
R = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server"
G = R + r"\_gl_rebuild"
OUT = io.open(G + r"\dryrun_report.txt", "w", encoding="utf-8")
def P(*a):
    print(*a); OUT.write(" ".join(str(x) for x in a) + "\n")

cc = opencc.OpenCC("s2twp")  # simplified -> traditional (with phrase variants)
def s2t(s):
    return cc.convert(s) if s else s
def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())

# ---- load reference data ----
db = json.load(io.open(G + r"\db_names.json", encoding="utf-8"))
cache = json.load(io.open(G + r"\a2h_cache.json", encoding="utf-8"))
bak = json.load(io.open(R + r"\data_craft_gl.json.bak", encoding="utf-8"))
tw = json.load(io.open(R + r"\data_craft.json", encoding="utf-8"))
meta = json.load(io.open(os.path.expandvars(r"%TEMP%\glmeta.json"), encoding="utf-8"))
twq = tw.get("craft_qr", {})
mi = {str(it[0]): it for it in meta.get("items", [])}
bak_r = set(bak.get("craft_r", {}).keys())
bak_n = {norm(v): k for k, v in ((k, html.unescape(v)) for k, v in bak.get("craft_n", {}).items())}

# build name->ids from all sources
n2i = defaultdict(set)
for i, n in db.items():
    n2i[norm(html.unescape(n))].add(str(i))
for i, rec in cache.items():
    if rec.get("name"):
        n2i[norm(html.unescape(rec["name"]))].add(str(i))
for k, v in bak.get("craft_n", {}).items():
    n2i[norm(html.unescape(v))].add(str(k))
# TW craft names too
for k, v in tw.get("craft_n", {}).items():
    n2i[norm(html.unescape(v))].add(str(k))

def kr_of(i):
    return (cache.get(i) or {}).get("kr")

def resolve(en, faction):
    """Return (best_id, all_candidates, ambiguous_flag)."""
    cands = n2i.get(norm(en), set())
    if not cands:
        return None, set(), False
    want = "l" if faction == "天族" else "d"
    def score(i):
        return (
            1 if i in mi else 0,          # in META
            1 if i in bak_r else 0,       # in old GL bak
            0 if kr_of(i) else 1,         # not kr (kr False->1)
            1 if twq.get(i) == want else 0,  # qr matches faction
        )
    ranked = sorted(cands, key=lambda i: (-score(i)[0], -score(i)[1], -score(i)[2], -score(i)[3], int(i)))
    best = ranked[0]
    # ambiguous if top-2 have identical score tuples
    amb = len(ranked) > 1 and score(ranked[0]) == score(ranked[1])
    return best, cands, amb

# ---- parse table ----
wb = openpyxl.load_workbook(G + r"\recipes.xlsx", read_only=True, data_only=True)
ws = wb["材料明细"]
rows = [r for r in ws.iter_rows(values_only=True)]
hdr = rows[0]
P("HEADER:", [str(h) for h in hdr])
data = rows[1:]

# distinct 材料类型 / 制作方式
mtypes = defaultdict(int); modes = defaultdict(int)
for r in data:
    if not r or not r[0]: continue
    mtypes[r[4]] += 1; modes[r[1]] += 1
P("材料类型 values:", dict(mtypes))
P("制作方式 values:", dict(modes))

# group
groups = defaultdict(list)
for r in data:
    if not r or not r[0]: continue
    fac, mode, tcn, bcn, mtype, mname, qty, men, ten = r[:9]
    base = "" if bcn in (None, "—", "-") else str(bcn).strip()
    key = (str(fac).strip(), str(mode).strip(), str(ten).strip(), base)
    groups[key].append({"mtype": mtype, "mname": str(mname).strip() if mname else "",
                        "men": str(men).strip() if men else "", "qty": qty})

P("\nTotal groups:", len(groups))
craft_g = {k: v for k, v in groups.items() if k[1] == "制造"}
inherit_g = {k: v for k, v in groups.items() if k[1] == "继承打造"}
P("craft groups:", len(craft_g), " inherit groups:", len(inherit_g))

# ---- resolve targets ----
P("\n==== TARGET RESOLUTION DIAGNOSTICS ====")
unresolved = []
ambiguous = []
nonmeta = set()
target_ids = {}   # (fac,ten) -> id
for (fac, mode, ten, base), mats in sorted(groups.items()):
    tid, cands, amb = resolve(ten, fac)
    if tid is None:
        unresolved.append((fac, mode, ten, sorted(cands)))
    else:
        target_ids[(fac, ten)] = tid
        if amb:
            ambiguous.append((fac, mode, ten, tid, sorted(cands)))
        if tid not in mi:
            nonmeta.add((ten, tid))

P("Unresolved targets:", len(unresolved))
for u in unresolved[:30]: P("   NOID", u)
P("\nAmbiguous (top-2 tie):", len(ambiguous))
for a in ambiguous[:40]: P("   AMB", a)
P("\nNon-META resolved targets:", len(nonmeta))
for nm in sorted(nonmeta): P("   NOMETA", nm)

OUT.close()
P("\n(report written)")