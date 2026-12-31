# -*- coding: utf-8 -*-
import json
import io
import re
import sys

db = json.load(io.open(r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server\_gl_rebuild\db_names.json", encoding="utf-8"))


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


idx = {}
for rid, nm in db.items():
    idx.setdefault(norm(nm), []).append((rid, nm))

targets = ["Artisan's Refining Stone", "Artisan's Ultimate Refining Stone",
           "Expert's Refining Stone", "Ancient Spirit Bow", "Ancient Spirit Staff",
           "Balaur's Essence", "Fresh Azpha", "Calendula", "Fresh Calendula", "Azpha",
           "Splendent True Dragon Lord Bow", "True Dragon Lord Bow",
           "Magic Crystal", "Spiritstone Powder", "Wrathful Mind",
           "Enhanced Thick Balaur Scale", "Radiant Yggdrasil Log", "Radiant Odyle"]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
for t in targets:
    print(t, "->", idx.get(norm(t)) or "NONE")