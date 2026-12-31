# -*- coding: utf-8 -*-
import json, io, csv
from collections import Counter

names = json.load(io.open('/opt/th/item_names_full.json', encoding='utf-8-sig'))
tw = json.load(io.open('/opt/th/data_craft.json', encoding='utf-8'))
qr = tw.get('craft_qr', {})

ids = ['110130013','110130014','110130015','110130016','110130017','110130019','110130020','110130021',
       '110130087','110130088','110130089','110130090','110130094','110130095','110130096','110130098',
       '110130099','110130106','110130107','110130108','110130109','110130112','110130113','110130116','110130117',
       '110420001','110420002','110420017','110420018','110420019','110420020','110420021','110420022',
       '110430015','110430016','110430019','110430020','110430023','110430024','110430087','110430088',
       '110430094','110430095','110430098','110430099','110430102','110430103','110430106','110430107']

def csv_counts(path):
    c = Counter()
    try:
        with io.open(path, encoding='utf-8-sig', newline='') as f:
            for r in csv.DictReader(f):
                k = r.get('game_item_key')
                if k in idset:
                    c[k] += 1
    except IOError:
        pass
    return c

idset = set(ids)
twc = csv_counts('/opt/th/th_out/price_history_all.csv')
krc = csv_counts('/opt/th/th_out/price_history_kr_all.csv')
glc = csv_counts('/opt/th/th_out/price_history_gl_all.csv')

print('id | name | tw_qr | TW_rows | KR_rows | GL_rows')
for k in ids:
    print('%s | %s | %s | %d | %d | %d' % (k, names.get(k, '?'), qr.get(k, '-'), twc.get(k, 0), krc.get(k, 0), glc.get(k, 0)))

# CSV time windows
for tag, path in [('TW', '/opt/th/th_out/price_history_all.csv'), ('KR', '/opt/th/th_out/price_history_kr_all.csv'), ('GL', '/opt/th/th_out/price_history_gl_all.csv')]:
    try:
        first = last = None
        with io.open(path, encoding='utf-8-sig', newline='') as f:
            for r in csv.DictReader(f):
                t = r.get('fetched_at')
                if not first:
                    first = t
                last = t
        print('%s CSV window: %s .. %s' % (tag, first, last))
    except IOError:
        print('%s CSV: missing' % tag)

src = io.open('/opt/th/th_dashboard.py', encoding='utf-8').read()
i = src.find('KEEP_DAYS')
print(src[i:i+60])