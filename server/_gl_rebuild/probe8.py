# -*- coding: utf-8 -*-
import json, io, os, re, sys, html
from collections import defaultdict
import opencc
import openpyxl

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
R = r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server"
G = R + r"\_gl_rebuild"
OUT = io.open(G + r"\dl_cross_report.txt", "w", encoding="utf-8")
def P(*a): OUT.write(" ".join(str(x) for x in a) + "\n")

cc = opencc.OpenCC("s2twp")
def s2t(s): return cc.convert(s) if s else s
def norm(s): return re.sub(r"[^a-z0-9]", "", (s or "").lower())
def unesc(s): return html.unescape(s) if s else s

db = json.load(io.open(G + r"\db_names.json", encoding="utf-8"))
cache = json.load(io.open(G + r"\a2h_cache.json", encoding="utf-8"))
meta = json.load(io.open(os.path.expandvars(r"%TEMP%\glmeta.json"), encoding="utf-8"))
mi = {str(it[0]): it for it in meta.get("items", [])}

# en_name -> ids (db_names only, the canonical item DB names)
en2id = defaultdict(set)
for i, n in db.items():
    en2id[norm(unesc(n))].add(str(i))

P("== META 龍王 items: id / META-CN / db_names-EN / cache-name / kr ==")
dl = sorted([(iid, it) for iid, it in mi.items() if "龍王" in (it[1] or "")], key=lambda z: (z[1][1], z[0]))
for iid, it in dl:
    # find EN name(s) in db_names for this id
    ens = [unesc(n) for i2, n in db.items() if str(i2) == iid]
    cn = (cache.get(iid) or {})
    P("   ", iid, it[1], "| dbEN:", ens, "| cache:", cn.get("name"), "kr=", cn.get("kr"))

P("\n== table Dragon Lord EN names -> db_names ids (in META?) ==")
wb = openpyxl.load_workbook(G + r"\recipes.xlsx", read_only=True, data_only=True)
ws = wb["材料明细"]
rows = [r for r in ws.iter_rows(values_only=True)][1:]
targs = {}
for r in rows:
    if not r or not r[0]: continue
    if r[8]:
        targs[str(r[8]).strip()] = str(r[2]).strip() if r[2] else ""
dl_targets = {en: cn for en, cn in targs.items() if "dragon lord" in en.lower()}
for en in sorted(dl_targets):
    ids = sorted(en2id.get(norm(en), []))
    inmeta = [i for i in ids if i in mi]
    P("   ", en, "|", dl_targets[en], "| dbIDs:", ids, "| inMETA:", inmeta)
OUT.close()
print("done", len(dl_targets), "dragon lord targets")