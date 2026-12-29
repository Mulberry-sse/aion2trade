# -*- coding: utf-8 -*-
"""
charstats_engine.py — 從 NCSoft 角色屬性封包 (opcode 18742 全快照 / 18998 更新)
在本地重現 bnshive 的 stats-analysis (groupedStats)。

資料流:
    probe 攔截 18742/18998 → POST {stats:{statId:value}, ...} → 本引擎 → groupedStats
    calc.html 優先讀本地 /api/chars/stats, 讀不到再 fallback bnshive。

映射來源:
    - NotMeter.decompiled.cs CharacterStatsPacketParser 常量表 (statId →  packet 名)
    - 蛙小跳 capture (2026-12-28) vs bnshive 逐項比對驗證 (30 項精確吻合)
    - 六維屬性 stat1-6 = str/dex/int/con/agi/wis, 元素 stat7-17 (跳過12) 全部驗證吻合

標度 (scale):
    raw  = 封包值即為最终值 (攻擊/防禦/血量/命中/迴避/爆擊... 等固定值)
    pct  = 封包值 ÷ 100 (百分比類: 增幅/率/速度/冷却... 等, 封包以 ×100 整數傳送)

合成 (synthesis):
    cooltimedecrease     = stat215/100 + illusion(stat9)×0.1   (stat215 內含守護力, 不含幻象轉換)
    amplifyfrontbackattack = stat609/100 (指紋吻合: 100→1.0 = bnshive 項鍊 +1)

注意:
    - 封包只給總值, 無法像 bnshive 分解到裝備欄位; sources 統一標 "packet"。
    - weapondamage 內含守護力(daevanion) +95 節點 (98% 角色), 封包無法分解 →
      l22 波動基礎對「有該節點」的角色會比 bnshive 高 95。蛙小跳無此節點, 精確。
"""

import struct

# ---------------------------------------------------------------------------
# 封包解析 (18742 全快照 / 18998 更新)
# ---------------------------------------------------------------------------

def _read_varint(buf, off):
    result = 0
    shift = 0
    while off < len(buf):
        b = buf[off]
        off += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, off
        shift += 7
    return None, off


def parse_entries(body, has_actor_id):
    """解析 18742/18998 body → (statId→value dict, maxHp, actorId|None)。

    18742: [00 00][varint count][count×(u16 statId + i32 val)][i64 MaxHp]
    18998: [varint actorId][varint count][entries][i64 MaxHp]
    """
    stats = {}
    b = body
    off = 0
    actor_id = None
    if has_actor_id:
        actor_id, off = _read_varint(b, off)
    # 18742 有 2 個前置 00 00 位元組 (由呼叫端跳過), 此處只吃 count
    cnt, off = _read_varint(b, off)
    if cnt is None:
        return stats, None, actor_id
    for _ in range(cnt):
        if off + 6 > len(b):
            break
        sid = struct.unpack_from("<H", b, off)[0]
        val = struct.unpack_from("<i", b, off + 2)[0]
        off += 6
        stats[sid] = val
    max_hp = None
    if off + 8 <= len(b):
        max_hp = struct.unpack_from("<q", b, off)[0]
    return stats, max_hp, actor_id


def parse_snapshot_body(body):
    """18742 CharAllStats_RS body (前置 00 00 已剔除)。"""
    return parse_entries(body, has_actor_id=False)


def parse_update_body(body):
    """18998 CharStatsUpdate_NT body。"""
    return parse_entries(body, has_actor_id=True)


def parse_frames_bin(path):
    """解析 frames.bin → 最終 statId→value dict (18742 快照 + 全部 18998 依時序覆蓋)。

    僅供離線重處理舊 capture 使用; 線上管線由 probe 直接 POST statId dict。
    """
    data = open(path, "rb").read()
    off = 4
    final = {}
    updates = []
    while off < len(data):
        typ = data[off]
        if typ == 1:
            ts, dirn, conn, op, flags = struct.unpack_from("<qBHHB", data, off + 1)
            blen = struct.unpack_from("<I", data, off + 15)[0]
            off += 19
            body = data[off:off + blen]
            off += blen
            if conn != 0:
                continue
            if op == 18742:
                stats, _mh, _aid = parse_snapshot_body(body[2:])
                final.update(stats)
            elif op == 18998:
                stats, _mh, aid = parse_update_body(body)
                updates.append((ts, stats))
        elif typ == 2:
            slen = struct.unpack_from("<H", data, off + 9)[0] if off + 11 <= len(data) else 0
            off += 9 + slen
            if slen == 0 or off > len(data):
                break
    updates.sort(key=lambda x: x[0])
    for _ts, e in updates:
        final.update(e)
    return final


# ---------------------------------------------------------------------------
# statId → bnshive statName 對映表
# ---------------------------------------------------------------------------

# 固定值 (raw): 封包值即為最終值
RAW_MAP = {
    # 六維屬性
    1: "str", 2: "dex", 3: "int", 4: "con", 5: "agi", 6: "wis",
    # 元素 (神聖力場/萬神殿), 跳過 12
    7: "justice", 8: "freedom", 9: "illusion", 10: "life", 11: "time",
    13: "destruction", 14: "death", 15: "wisdom", 16: "destiny", 17: "space",
    # 攻擊 / 傷害
    19: "fixingdamage",          # AdditionalAttack 固定攻擊
    31: "weapondamage",          # MaximumAttack 最大攻擊力
    33: "weaponmindamage",       # MinimumAttack 最小攻擊力
    50: "bossnpcadddamage",      # BossAttack
    56: "pveadddamage",          # PveAttack
    69: "sealstoneadddamage",    # SealstoneAdditionalDamage 刻印石
    317: "weaponfixingdamage",   # WeaponAttack 武器固定攻擊
    # 防禦
    41: "criticaldamagedefense", # CriticalDefensePower
    51: "bossnpcdefense",        # BossDefense
    52: "defense",               # Defense
    57: "pvedamagedefense",      # PveDefense
    284: "defensepierce",        # Penetration 貫穿
    307: "armordefense",         # ArmorDefense
    312: "armorevasion",         # ArmorEvasion
    # 命中 / 迴避 / 爆擊
    104: "accuracy",
    110: "pveaccuracy",
    116: "evasion",
    122: "pveevasion",
    128: "critical",
    133: "criticalresist",
    255: "block",
    318: "weaponaccuracy",
    # 資源
    193: "hpmax",
    199: "mpmax",
}

# 百分比 (pct): 封包值 ÷ 100
PCT_MAP = {
    28: "amplifyalldamage",       # DamageAmplification 傷害增幅
    32: "amplifyweapondamage",    # WeaponDamageAmplification
    44: "amplifycriticaldamage",  # CriticalDamageAmplification 爆擊傷害增幅
    47: "decreasecriticaldamage", # CriticalDamageResistance (低 Confidence: 22.56 vs 20)
    70: "decreasedamage",         # DamageResistance (低 Confidence: 18.25 vs 10)
    74: "decreaseweapondamage",   # WeaponDamageResistance
    146: "additionalhitrate",     # AdditionalHitAccuracy 多段打擊
    158: "abnormalaccuracy",      # AbnormalAccuracy 異常命中
    159: "abnormalresistance",    # AbnormalResistance 異常抵抗
    196: "maxhpratio",
    197: "maxmpratio",
    205: "movespeed",             # MoveSpeed 移動速度 (含轉換+翅膀/buff)
    282: "combatspeed",           # CombatSpeed 戰鬥速度 (內含時間轉換)
    379: "pveamplifydamage",      # PveDamageAmplification
    380: "pvedecreasedamage",     # PveDamageReduction
    # *Increase 家族 = 客戶端最终比率 (已驗證 425-430,432 精確吻合)
    425: "damageratio",
    426: "defenseratio",
    427: "accuracyratio",
    428: "evasionratio",
    429: "criticalratio",
    430: "criticalresistratio",
    432: "blockratio",
    # 完美 / 强击 / 回復 / 鐵壁
    442: "perfect",
    443: "hardhit",
    444: "restoration",
    445: "ironwall",
    446: "perfectresist",
    447: "hardhitresist",
    448: "ignorerestoration",
    449: "ignoreironwall",
    # Boss
    520: "bossnpcamplifydamage",
    521: "bossnpcdecreasedamage",
}

# 合成 statName → 函數(statdict) → 值。回傳 None 表示不輸出。
#  these 需要 cross-stat 計算, 不能用單一 statId 直出。
ILLUSION_SID = 9       # 幻象 (illusion) 元素 statId
WISDOM_SID = 15        # 智慧 (wisdom) 元素 statId
COOLDOWN_SID = 215     # CooldownReduction (內含守護力, 不含幻象轉換)
COOLDOWN_INCREASE_SID = 433  # CooldownReductionIncrease (蛙小跳 capture 中缺席)
FRONTBACK_SID = 609    # 指紋吻合 amplifyfrontbackattack (100→1.0 = 項鍊 +1)
BACK_AMP_SID = 102     # BackAttackAmplification
FRONT_AMP_SID = 589    # FrontAttackAmplification


def _synth_cooltime(sd):
    # stat215 只含守護力部分; 幻象轉換 (illusion×0.1) 不在 stat215 內, 需補上。
    # 若 433 (CooldownReductionIncrease) 存在則優先用它 (客戶端已含轉換)。
    base = sd.get(COOLDOWN_SID)
    inc = sd.get(COOLDOWN_INCREASE_SID)
    ill = sd.get(ILLUSION_SID, 0)
    if inc is not None:
        return (base or 0) / 100.0 + inc / 100.0
    if base is None and not ill:
        return None
    return (base or 0) / 100.0 + ill * 0.1


def _synth_frontback(sd):
    # bnshive amplifyfrontbackattack: 項鍊「前後方攻擊傷害+1%」。
    # capture 中 stat102/589 缺席, 但 stat609=100 → 1.0 與 bnshive=1 指紋吻合。
    v = sd.get(FRONTBACK_SID)
    if v:
        return v / 100.0
    b = sd.get(BACK_AMP_SID)
    f = sd.get(FRONT_AMP_SID)
    if b is None and f is None:
        return None
    return ((b or 0) + (f or 0)) / 100.0


def _synth_mpuse(sd):
    # mpuseincrease = −wisdom×0.1 (驗證: wisdom 66 → −6.6)
    w = sd.get(WISDOM_SID)
    if w is None:
        return None
    return -w * 0.1


SYNTH_MAP = {
    "cooltimedecrease": _synth_cooltime,
    "amplifyfrontbackattack": _synth_frontback,
    "mpuseincrease": _synth_mpuse,
}

# ---------------------------------------------------------------------------
# 遊戲面板最終值合成 (2026-12-29 蛙小跳截圖 6/6 精確驗證)
#   面板固定值 = 基础值 × (1 + 對應ratio/100); 命中/迴避另疊加
#   武器命中/護甲迴避 基础值。公式:
#     命中   = (accuracy + weaponaccuracy) × (1 + accuracyratio/100)
#     迴避   = (evasion + armorevasion)    × (1 + evasionratio/100)
#     暴擊   = critical    × (1 + criticalratio/100)
#     暴擊抵抗 = criticalresist × (1 + criticalresistratio/100)
#     格擋   = block       × (1 + blockratio/100)
#     生命力 = hpmax       × (1 + maxhpratio/100)
#   验证值: (1392+220)×1.095=1765.1→1765; (872+71)×1.169=1102.4→1102;
#   1191×1.134=1350.6→1350; 1003×1.139=1142.4→1142; 272×1.197=325.6→325;
#   19851×1.365=27096.6→27097。
#   格式: statName → (主基础sid, 附加基础sid|None, ratio_sid)
#   基础值項仍由 RAW_MAP  separately 輸出; 此處為額外合成項, 不影響現有欄位。
# ---------------------------------------------------------------------------
GAME_PANEL_SYNTH = {
    "accuracyfinal":       (104, 318, 427),  # accuracy + weaponaccuracy, accuracyratio
    "evasionfinal":        (116, 312, 428),  # evasion + armorevasion, evasionratio
    "criticalfinal":       (128, None, 429),
    "criticalresistfinal": (133, None, 430),
    "blockfinal":          (255, None, 432),
    "hpmaxfinal":          (193, None, 196),  # maxhpratio
}


# ---------------------------------------------------------------------------
# 核心: statId dict → bnshive 格式 groupedStats
# ---------------------------------------------------------------------------

def _round1(v):
    return round(v + 0.0, 10)


def build_groupedstats(statdict, include_zero=False):
    """statId→value dict → bnshive 格式 groupedStats list。

    輸出 [{statName, totalValue, sources:[{source, value}]}]。
    封包只有總值, 故 sources 統一為 [{"source":"packet","value":total}]。
    預設只輸出非零 statName (與 bnshive 一致, bnshive 不列 0 值屬性)。
    """
    out = []
    seen = set()

    for sid, name in RAW_MAP.items():
        if sid in statdict:
            total = statdict[sid]
            if total == 0 and not include_zero:
                continue
            out.append({"statName": name, "totalValue": total,
                        "sources": [{"source": "packet", "value": total}]})
            seen.add(name)

    for sid, name in PCT_MAP.items():
        if sid in statdict:
            total = _round1(statdict[sid] / 100.0)
            if total == 0 and not include_zero:
                continue
            out.append({"statName": name, "totalValue": total,
                        "sources": [{"source": "packet", "value": total}]})
            seen.add(name)

    for name, fn in SYNTH_MAP.items():
        if name in seen:
            continue
        val = fn(statdict)
        if val is None:
            continue
        val = _round1(val)
        if val == 0 and not include_zero:
            continue
        out.append({"statName": name, "totalValue": val,
                    "sources": [{"source": "packet", "value": val}]})

    # 遊戲面板最終值 (見 GAME_PANEL_SYNTH 註解; 6/6 截圖驗證)
    for name, (base_sid, extra_sid, ratio_sid) in GAME_PANEL_SYNTH.items():
        if name in seen or base_sid not in statdict:
            continue
        base = statdict[base_sid]
        if extra_sid is not None:
            base += statdict.get(extra_sid, 0)
        ratio_pct = statdict.get(ratio_sid, 0) / 100.0   # ×100 整數 → 百分比 (950→9.5)
        val = _round1(base * (1.0 + ratio_pct / 100.0))  # 百分比 → 倍率
        if val == 0 and not include_zero:
            continue
        out.append({"statName": name, "totalValue": val,
                    "sources": [{"source": "packet", "value": val}]})

    out.sort(key=lambda g: g["statName"])
    return out


def build_stats_payload(statdict, name=None, server_id=None, char_id=None,
                        cls=None, level=None, max_hp=None):
    """組出與 bnshive /api/stats 同形的 payload (groupedStats 為主)。"""
    grouped = build_groupedstats(statdict)
    payload = {
        "groupedStats": grouped,
        "computedStats": [],
        "factors": [],
        "modelType": "PVE",
    }
    meta = {}
    if name is not None:
        meta["name"] = name
    if server_id is not None:
        meta["serverId"] = server_id
    if char_id is not None:
        meta["charId"] = char_id
    if cls is not None:
        meta["cls"] = cls
    if level is not None:
        meta["level"] = level
    if max_hp is not None:
        meta["maxHp"] = max_hp
    if meta:
        payload["charInfo"] = meta
    return payload