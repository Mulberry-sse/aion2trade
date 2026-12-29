# -*- coding: utf-8 -*-
r"""國際服(GL) gl_config.json 產生器 — 由 serverId 公式推算全部區服並對映名稱.

serverId 結構 (2026-12-30 探測確認):
    serverId = 種族*1000 + 大區*100 + 編號(01起)
    種族: 1=天族(Elyos, f="T")  2=魔族(Asmo, f="M")
    大區: 1=北美東  2=北美西  3=歐洲  4=南美  5=亞洲
    交易行(AH) sid = serverId + 10000 ; 兌換所(exch) sid = serverId
    世界市場(無 +10000 變體)按大區分5組, 個位數=大區偏移(0亞服/1北美東/2北美西/3歐服/4南美):
      天AH 60-64, 魔AH 70-74, 天兌換 80-84, 魔兌換 90-94 -> 共20個世界sid.

名稱對映 (玩家指定 2026-12-30): 各大區取各種族「主名單」的前 N 個 (N=該大區該種族區數)。
    例: 亞洲天魔各10區 -> 取天1..10 / 魔1..10 的名字; 歐洲「全部區」-> 天23/魔24 全取。
    同一編號在不同大區同名屬正常 (如 天1=Siel 在每個大區都有), 前端按大區 optgroup 分組區分。

各區區數 (邊界探測 + 玩家確認): 北美東 天9/魔9, 北美西 天5/魔5, 南美 天6/魔6,
    亞洲 天10/魔10, 歐洲 天23/魔24  =>  共 107 區 (天53 / 魔54)。
    注: 歐洲魔24=Altgars 探測回 0 筆 (與不存在服的邊界相同), 依玩家名單保留, 待確認。

用法: python gen_gl_config.py   (重新產生同目录 gl_config.json; 覆蓋即熱生效, 無需重啟)
"""
import json
import os

WS = os.path.dirname(os.path.abspath(__file__))

# 天族(Elyos) 主名單 1..23
ELYOS = ["Siel", "Nezekan", "Vaizel", "Kaisinel", "Yustiel", "Ariel", "Fregion",
         "Meslamtaeda", "Hithanya", "Nania", "Tahavatha", "Luteros", "Phernos",
         "Daminu", "Kasaka", "Bakarma", "Tsenka", "Kochi", "Ishtar", "Tiamat",
         "Gauss", "Lamuatan", "Nathara"]
# 魔族(Asmo) 主名單 1..24
ASMO = ["Israphel", "Zikel", "Triniel", "Lumiel", "Marchutan", "Azphel", "Ereshkigal",
        "Beritra", "Nemon", "Hadala", "Ludra", "Ulgorn", "Mumin", "Odar", "Zemurru",
        "Kromede", "Quai", "Baba", "Fafnir", "Indnath", "Agnita", "Atiel", "Tassin",
        "Altgars"]

# 大區碼 -> (前端分組名 major, 天族區數, 魔族區數)
REGIONS = {
    1: ("北美東", 9, 9),
    2: ("北美西", 5, 5),
    3: ("歐服", 23, 24),
    4: ("南美", 6, 6),
    5: ("亞服", 10, 10),
}
# 前端區服下拉 optgroup 順序 (META.majors)
MAJORS = ["歐服", "亞服", "北美西", "北美東", "南美"]

servers, regions, xregions = [], [], []
# 世界市場 (固定, 不进 regions/xregions — 前端有獨立世界按鈕)
# 2026-12-31 探測: 世界市場按大區分5組, 每組4個sid (天AH/魔AH/天兌換/魔兌換):
#   天AH 60-64, 魔AH 70-74, 天兌換 80-84, 魔兌換 90-94; 個位數=大區偏移:
#   0=亞服 1=北美東 2=北美西 3=歐服 4=南美 (價格探測+市場規模雙重印證).
#   同一個 GL token 可抓全部20個世界sid (無需分區 token/參數); 原本只抓 +0=亞服 4個.
WORLD_OFF = [("亞服", 0), ("北美東", 1), ("北美西", 2), ("歐服", 3), ("南美", 4)]
WORLD_FAM = [("T", "ah", 60, "天族世界交易行"), ("M", "ah", 70, "魔族世界交易行"),
             ("T", "exch", 80, "天族世界兌換所"), ("M", "exch", 90, "魔族世界兌換所")]
worlds = []
for _g, _off in WORLD_OFF:
    for _f, _t, _base, _nm in WORLD_FAM:
        worlds.append({"sid": _base + _off, "f": _f, "t": _t, "g": _g})
        servers.append([_base + _off, "%s %s" % (_g, _nm)])

for rc in (1, 2, 3, 4, 5):
    major, n_t, n_m = REGIONS[rc]
    for faction, fname, names, cnt, f in ((1, "天", ELYOS, n_t, "T"),
                                          (2, "魔", ASMO, n_m, "M")):
        for n in range(1, cnt + 1):
            sid = faction * 1000 + rc * 100 + n          # 兌換所 sid
            disp = "%s %s%d" % (names[n - 1], fname, n)  # 顯示名: "<名> 天<N>"
            servers.append([sid + 10000, disp + "·交易行"])
            servers.append([sid, disp + "·兌換所"])
            regions.append({"n": disp, "sid": sid + 10000, "f": f, "g": major})
            xregions.append({"n": disp, "sid": sid, "f": f, "g": major})

cfg = {
    "_說明": ("國際服(GL)完整配置 — 由 serverId 公式推算: serverId=種族*1000+大區*100+編號; "
              "交易行sid=+10000, 兌換所sid=serverId. 名稱取各種族主名單前N個(N=該大區區數), "
              "同編號跨大區同名, 前端按大區optgroup分組. 共107區(天53/魔54)+20世界(5大區×天魔×AH/兌換). "
              "世界市場個位數=大區偏移: 0亞服/1北美東/2北美西/3歐服/4南美 (worlds[].g). "
              "歐洲魔24=Altgars探測0筆(待確認). 產生器: gen_gl_config.py (重跑即覆蓋, 熱生效)."),
    "majors": MAJORS,
    "servers": servers,
    "regions": regions,
    "xregions": xregions,
    "worlds": worlds,
    "world_ah": [70, 60],
    "world_exch": [90, 80],
}

out = os.path.join(WS, "gl_config.json")
with open(out, "w", encoding="utf-8") as fh:
    json.dump(cfg, fh, ensure_ascii=False, indent=2)

# 校驗輸出
per = {}
for r in regions:
    per[r["g"]] = per.get(r["g"], 0) + 1
print("wrote %s" % out)
print("servers=%d regions=%d xregions=%d worlds=%d" % (len(servers), len(regions), len(xregions), len(worlds)))
wper = {}
for w in worlds:
    wper[w["g"]] = wper.get(w["g"], 0) + 1
print("worlds per major: %s" % json.dumps(wper, ensure_ascii=False))
print("regions per major: %s" % json.dumps(per, ensure_ascii=False))
print("T=%d M=%d" % (sum(1 for r in regions if r["f"] == "T"),
                     sum(1 for r in regions if r["f"] == "M")))