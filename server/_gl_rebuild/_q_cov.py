# -*- coding: utf-8 -*-
import json, io

tw = json.load(io.open('/opt/th/data_craft.json', encoding='utf-8'))
qr = tw.get('craft_qr', {})
print('TW craft_qr entries:', len(qr))
from collections import Counter
print('qr values:', Counter(qr.values()))
json.dump(qr, io.open('/tmp/tw_qr.json', 'w', encoding='utf-8'), ensure_ascii=False)

cat = json.load(io.open('/opt/th/th_out/item_catalog.json', encoding='utf-8'))
items = cat.get('items', {})
print('item_catalog items:', len(items))

names = json.load(io.open('/opt/th/item_names_full.json', encoding='utf-8-sig'))
print('item_names_full:', len(names))

# coverage check for dragon lord ids
probe = ['110130015','110130019','110130087','110130088','110230015','110230087','110230106',
         '110430015','110430019','110430087','110430088','110420001','110420002',
         '310240013','310240015','110130013','110130014']
for k in probe:
    c = items.get(k)
    print(k, names.get(k, '?'), '->', json.dumps(c, ensure_ascii=False)[:200] if c else 'NOT IN CATALOG')

# how many catalog items have c1
n_c1 = sum(1 for v in items.values() if v.get('c1'))
print('catalog with c1:', n_c1)
# categories overview
cc = Counter(v.get('c1') for v in items.values())
print('c1 distribution:', dict(cc))
# grade distribution
gg = Counter(v.get('g') for v in items.values())
print('grade distribution:', dict(gg))