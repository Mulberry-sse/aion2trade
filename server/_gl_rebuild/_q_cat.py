# -*- coding: utf-8 -*-
import json, io

src = io.open('/opt/th/th_dashboard.py', encoding='utf-8').read()
i = src.find('def cat_map')
print('=== cat_map ===')
print(src[i:i+500])

for p in ['/opt/th/th_out/item_catalog.json', '/opt/th/nc_items_new.json']:
    print('===', p, '===')
    try:
        d = json.load(io.open(p, encoding='utf-8'))
        print('type:', type(d).__name__, 'len:', len(d))
        if isinstance(d, dict):
            for k in list(d)[:3]:
                print(k, '->', json.dumps(d[k], ensure_ascii=False)[:300])
        else:
            print(json.dumps(d[:2], ensure_ascii=False)[:600])
    except Exception as e:
        print('ERR', e)