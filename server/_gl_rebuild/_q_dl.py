# -*- coding: utf-8 -*-
import json, io, csv
from collections import Counter, defaultdict

names = json.load(io.open('/opt/th/item_names_full.json', encoding='utf-8-sig'))
id2name = names  # id -> CN trad

targets = ['真龍王長劍','閃耀的真龍王長劍','乾龍王長劍','閃耀的乾龍王長劍',
           '天龍王長劍','閃耀的天龍王長劍','魔龍王長劍','閃耀的魔龍王長劍',
           '真龍王弓','閃耀的真龍王弓','乾龍王弓','天龍王弓','魔龍王弓',
           '應龍王弓','夔龍王弓','黑龍王弓','暗龍王弓','白龍王弓','鳴龍王弓','創龍王弓','滅龍王弓','玄龍王弓','赤龍王弓']
t2ids = defaultdict(list)
for k, v in id2name.items():
    if v in targets:
        t2ids[v].append(k)
print('--- name -> ids (item_names_full) ---')
for t in targets:
    print(t, '->', sorted(t2ids[t], key=int))

rows = Counter()
with io.open('/opt/th/th_out/price_history_gl_all.csv', encoding='utf-8-sig', newline='') as f:
    for r in csv.DictReader(f):
        rows[r['game_item_key']] += 1
allids = set()
for t in targets:
    allids.update(t2ids[t])
print('--- GL CSV row counts (traded?) ---')
for k in sorted(allids, key=int):
    print(k, id2name.get(k, '?'), 'rows=%d' % rows.get(k, 0))

tw = json.load(io.open('/opt/th/data_craft.json', encoding='utf-8'))
twr = tw.get('craft_r', {})
twi = json.load(io.open('/opt/th/data_inherit.json', encoding='utf-8'))
twir = twi.get('inherit_r', {})
print('--- TW usage of these ids ---')
for k in sorted(allids, key=int):
    print(k, id2name.get(k, '?'), 'tw_craft' if k in twr else '', 'tw_inherit' if k in twir else '')
twn = {}
twn.update(tw.get('craft_n', {}))
twn.update(twi.get('inherit_n', {}))
twkeys = set(list(twr) + list(twir))
twdl = [(k, twn.get(k, '')) for k in twkeys if '龍王' in str(twn.get(k, ''))]
print('--- TW dragon-lord entries: %d ---' % len(twdl))
for k, n in sorted(twdl, key=lambda x: int(x[0]))[:60]:
    print(k, n)