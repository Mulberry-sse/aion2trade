# -*- coding: utf-8 -*-
# Temp unit test for _ocr_store (reset / capture-list filter / accumulate+dedup). Delete after use.
import importlib.util, os, tempfile, sys
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("thd", os.path.join(HERE, "th_dashboard.py"))
thd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(thd)

tmp = tempfile.mkdtemp()
thd.OCR_PATH = os.path.join(tmp, "ocrstats.json")
thd.OCRDB = {}

def labels(rec):
    return [p["label"] for p in (rec or {}).get("pairs", [])]

# 1) reset clears a character record
thd._ocr_store({"name": "T1", "pairs": [{"label": "最大攻击力", "value": 500, "pct": False}]})
assert "T1" in thd.OCRDB
thd._ocr_store({"name": "T1", "reset": True})
assert thd.OCRDB.get("T1") is None, "reset should clear"
print("1 reset-clear OK")

# 2) capture-list filter drops non-needed labels
thd._ocr_store({"name": "T1", "pairs": [
    {"label": "最大攻击力", "value": 500, "pct": False},
    {"label": "防御力", "value": 999, "pct": False},
    {"label": "命中率", "value": 1, "pct": True},
]})
rec = thd.OCRDB["T1"]
assert labels(rec) == ["最大攻击力"], labels(rec)
print("2 filter OK ->", labels(rec))

# 3) rescan same panel -> dedup, no double count
thd._ocr_store({"name": "T1", "pairs": [{"label": "最大攻击力", "value": 500, "pct": False}]})
rec = thd.OCRDB["T1"]
assert len(labels(rec)) == 1, labels(rec)
print("3 dedup-same OK ->", labels(rec))

# 4) two different 最大攻击力 values (pet + wings) -> both kept for f17 sum
thd._ocr_store({"name": "T1", "pairs": [{"label": "最大攻击力", "value": 300, "pct": False}]})
rec = thd.OCRDB["T1"]
wvals = sorted(p["value"] for p in rec["pairs"] if p["label"] == "最大攻击力")
assert wvals == [300, 500], wvals
print("4 multi-window OK ->", wvals)

# 5) single-script workflow (one client language): same traditional label rescanned -> dedup
thd._ocr_store({"name": "T2", "pairs": [{"label": "最大攻擊力", "value": 700, "pct": False}]})
thd._ocr_store({"name": "T2", "pairs": [{"label": "最大攻擊力", "value": 700, "pct": False}]})
rec = thd.OCRDB["T2"]
assert len([p for p in rec["pairs"] if "最大" in p["label"]]) == 1, labels(rec)
print("5 trad-rescan dedup OK ->", labels(rec))

# 6) reset + pairs in one call -> starts fresh with those pairs
thd._ocr_store({"name": "T1", "reset": True, "pairs": [{"label": "强击", "value": 42, "pct": False}]})
rec = thd.OCRDB["T1"]
assert labels(rec) == ["强击"], labels(rec)
print("6 reset+pairs OK ->", labels(rec))

print("ALL PASS")