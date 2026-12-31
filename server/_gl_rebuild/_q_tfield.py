# -*- coding: utf-8 -*-
import json, io, csv
from collections import Counter

cat = json.load(io.open('/opt/th/th_out/item_catalog.json', encoding='utf-8'))['items']
names = json.load(io.open('/opt/th/item_names_full.json', encoding='utf-8-sig'))

# t-field check for 2nd-group ids vs 1st-group
first = ['110130015','110130017','110130019','110130021','110130087','110130088','110230087','110430015','110430019','110420001','110420002']
second = ['110130094','110130096','110130098','110130100','110130106','110130107','110230106','110430094','110430099','110420021','110420022','110130116','110130117']
print('--- 1st group t ---')
for k in first:
    c = cat.get(k) or {}
    print(k, names.get(k, '?'), 't=', c.get('t'), 'g=', c.get('g'))
print('--- 2nd group t ---')
for k in second:
    c = cat.get(k) or {}
    print(k, names.get(k, '?'), 't=', c.get('t'), 'g=', c.get('g'))

# global correlation: t vs traded in GL CSV
rows = Counter()
with io.open('/opt/th/th_out/price_history_gl_all.csv', encoding='utf-8-sig', newline='') as f:
    for r in csv.DictReader(f):
        rows[r['game_item_key']] += 1
tt = tf = ft = ff = 0
for k in names:
    c = cat.get(k)
    if not c:
        continue
    traded = rows.get(k, 0) > 0
    if c.get('t') and traded: tt += 1
    elif c.get('t') and not traded: tf += 1
    elif not c.get('t') and traded: ft += 1
    else: ff += 1
print('GL correlation: t&traded=%d t&notraded=%d notT&traded=%d notT&notraded=%d' % (tt, tf, ft, ff))

# how many 2nd-group-style names have BOTH t=true and t=false ids?
n2i = {}
for k, v in names.items():
    n2i.setdefault(v, []).append(k)
both = 0
only_false = 0
for nm, ids in n2i.items():
    ts = [cat.get(i, {}).get('t') for i in ids]
    if len(ids) > 1 and True in ts and False in ts:
        both += 1
    if all(t is False for t in ts) and ids:
        only_false += 1
print('names with mixed t (both true&false ids):', both, '| names whose ids are ALL t=false:', only_false)