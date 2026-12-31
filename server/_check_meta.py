import json, urllib.request, re, collections

html = urllib.request.urlopen('http://127.0.0.1:8787/').read().decode('utf-8', 'replace')
tok = re.search(r'window\.__DT = "([^"]+)"', html).group(1)

def get(u):
    req = urllib.request.Request(u, headers={'X-Data-Token': tok})
    return json.load(urllib.request.urlopen(req))

m = get('http://127.0.0.1:8787/api/gl/meta')
regs = m.get('regions', [])
cnt = collections.Counter((r.get('g'), r.get('f')) for r in regs)
for k in sorted(cnt, key=lambda x: (str(x[0]), str(x[1]))):
    sids = sorted(r['sid'] for r in regs if r.get('g') == k[0] and r.get('f') == k[1])
    print(k, cnt[k], 'sid range:', sids[0], '-', sids[-1], 'first5:', sids[:5])
ws = [w for w in m.get('worlds', []) if w.get('t') == 'ah']
print('AH worlds order:', [(w['sid'], w['g'], w['f']) for w in ws])
# 510116005 的材料在 sid 70 vs 12501 vs 12001 的价格
c = get('http://127.0.0.1:8787/api/data/craft?srv=gl')
r = c['craft_r']['510116005']
mats = [str(p[0]) for p in r.get('i', [])]
print('510116005 mats:', mats, 'cp:', r.get('cp'), 'c:', r.get('c'))
for sid in (70, 12501, 12001, 0):
    q = get('http://127.0.0.1:8787/api/craft?keys=' + ','.join(mats) + '&sid=%d&reg=gl' % sid)
    pr = q.get('prices', {})
    print('sid', sid, '->', {k: (v.get('p'), v.get('sid')) for k, v in pr.items()})