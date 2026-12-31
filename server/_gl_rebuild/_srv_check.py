# -*- coding: utf-8 -*-
import json, urllib.request

B = "http://localhost:8787"

def get(url):
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return r.status, r.read()
    except Exception as e:
        return None, str(e).encode()

st, body = get(B + "/api/data/token")
tok = json.loads(body)["t"] if st == 200 else ""
print("token_http", st, "tok?", bool(tok))

st, body = get(B + "/api/data/craft?srv=gl&t=" + tok)
print("craft_http", st)
cd = None
if st == 200:
    cd = json.loads(body)
    print("craft_r=%d craft_n=%d cn_fix=%d craft_cat=%d craft_qr=%d craft_g=%d" % (
        len(cd.get("craft_r", {})), len(cd.get("craft_n", {})), len(cd.get("cn_fix", {})),
        len(cd.get("craft_cat", {})), len(cd.get("craft_qr", {})), len(cd.get("craft_g", {}))))

st, body = get(B + "/api/data/inherit?srv=gl&t=" + tok)
print("inherit_http", st)
if st == 200:
    d = json.loads(body)
    ir = d.get("inherit_r", {})
    print("inherit_r=%d vs=%d inherit_n=%d" % (len(ir), sum(1 for v in ir.values() if v.get("vs")), len(d.get("inherit_n", {}))))
    for k in ("110420001", "110420002"):
        e = ir.get(k)
        if e:
            nm = d.get("inherit_n", {}).get(k, ["?"])[0]
            print("  %s %s b=%s vs=%s mats=%d" % (k, nm, e.get("b"), [x.get("b") for x in e.get("vs", [])], len(e.get("i", []))))

def prices(keys):
    st, b = get(B + "/api/craft?keys=" + ",".join(keys) + "&sid=&reg=gl&t=" + tok)
    if st != 200:
        print("  craft_api_http", st, b[:120])
        return {}
    j = json.loads(b)
    return j.get("prices", j)

if cd:
    rec = cd.get("craft_r", {}).get("110430015")
    if rec:
        keys = [str(m[0]) for m in rec["i"]]
        pr = prices(keys)
        print("TrueDragonBow(110430015) mats=%d priced=%d" % (len(keys), sum(1 for k in keys if k in pr)))
        for m in rec["i"]:
            k = str(m[0])
            p = pr.get(k)
            nm = cd.get("cn_fix", {}).get(k) or cd.get("craft_n", {}).get(k, "?")
            print("   ", k, nm, "x%s" % m[1], (p or {}).get("p") if isinstance(p, dict) else p)

pr2 = prices(["110430015", "110430020", "110430087", "110430045", "310440017"])
for k in ("110430015", "110430020", "110430087", "110430045", "310440017"):
    p = pr2.get(k)
    print("price", k, (p.get("p") if isinstance(p, dict) else p) if p else "NONE")
print("DONE")