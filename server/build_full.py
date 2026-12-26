# -*- coding: utf-8 -*-
"""build_full.py — 合成完整版 th_dashboard

外殼版 th_dashboard.py (進 git, 核心是存根) + 商業核心 th_core_blocks.py (私有, 不进 git)
=> th_dashboard_full.py (部署用, 不进 git)

用法: python build_full.py   (在 aion2trade/server/ 下, 或從任何位置用相對路徑)
部署腳本應上傳 th_dashboard_full.py 到伺服器 /opt/th/th_dashboard.py
"""
import os, sys, py_compile

HERE = os.path.dirname(os.path.abspath(__file__))
SHELL = os.path.join(HERE, "th_dashboard.py")
CORE = os.path.join(HERE, "th_core_blocks.py")
OUT = os.path.join(HERE, "th_dashboard_full.py")

# 外殼版 -> 完整版: 三塊核心的注入位置 (起始標記, 結束標記, 核心塊名)
JOINS = [
    ("# ---- questlog.gg 交易行對照 [核心未開源] ----", "def log(msg):", "QL"),
    ("class Index:", "IDX = Index(", "INDEX"),
    ("class _FBBLOCK(Exception):", "def _rl_check(ip, limit, kind):", "FB"),
]

def get_block(core, name):
    m1 = "===== BEGIN %s =====" % name
    m2 = "===== END %s =====" % name
    i = core.index(m1) + len(m1)
    j = core.index(m2)
    return core[i:j]

def main():
    text = open(SHELL, encoding="utf-8").read()
    core = open(CORE, encoding="utf-8").read()
    # 從後往前替换, 避免位置偏移
    for start, end, name in sorted(JOINS, key=lambda x: text.index(x[0]), reverse=True):
        text = text.replace(text[text.index(start):text.index(end, text.index(start))],
                            get_block(core, name), 1)
    # 外殼版文檔註釋 -> 完整版
    text = text.replace(
        "伺服器 [開源外殼版]\n核心模塊 (行情索引 Index / questlog 對照 / 挂單兜底抓取) 未開源,\n相關 API 會返回空數據。完整實現見商業版。\n",
        "伺服器\n", 1)
    open(OUT, "w", encoding="utf-8").write(text)
    py_compile.compile(OUT, doraise=True)
    print("OK: th_dashboard_full.py (%d chars)" % len(text))

if __name__ == "__main__":
    main()