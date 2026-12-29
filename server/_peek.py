# -*- coding: utf-8 -*-
import re
s = open(r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server\th_widget.html", encoding="utf-8").read()
i = s.find(":root{")
print(s[i:i+700])
print("=====HDR CSS=====")
m = re.search(r"#hdr\{[^}]*\}", s)
print(m.group(0) if m else "not found")
for pat in [r"\.hbtn\{[^}]*\}", r"\.hdrlogo\{[^}]*\}", r"\.wclose[^{]*\{[^}]*\}", r"#hdr\.[^{]*\{[^}]*\}"]:
    for mm in re.finditer(pat, s):
        print(mm.group(0)[:250])
print("=====HDR HTML=====")
j = s.find('id="hdr"')
print(s[j-150:j+1000])
print("=====body bg=====")
m2 = re.search(r"body\{[^}]*\}", s)
print(m2.group(0)[:300] if m2 else "")