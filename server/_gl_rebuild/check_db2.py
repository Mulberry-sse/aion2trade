# -*- coding: utf-8 -*-
import json
import io
import sys

db = json.load(io.open(r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server\_gl_rebuild\db_names.json", encoding="utf-8"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
for key in ["Refining Stone", "Essence", "Balaur"]:
    print("==", key)
    for rid, nm in db.items():
        if key.lower() in nm.lower():
            print("  ", rid, nm)