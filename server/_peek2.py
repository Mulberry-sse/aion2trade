# -*- coding: utf-8 -*-
import re
s = open(r"C:\Users\Administrator\Documents\Strata\Workspace\aion2trade\server\calc.html", encoding="utf-8").read()
i = s.find("<body>")
print(s[i:i+1200])
print("=====structure=====")
for m in re.finditer(r"<div class=.page-container.|<div id=.ctbar.|class=.site-foot.|<h1>|<div class=.tab-bar.|</body>", s):
    print(m.start(), repr(s[m.start():m.start()+70]))
