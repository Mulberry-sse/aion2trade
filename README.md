# Aion2trade · 交易助手

[![GitHub stars](https://img.shields.io/github/stars/Mulberry-sse/aion2trade?style=social)](https://github.com/Mulberry-sse/aion2trade)

> 《永恒之塔2》(Aion 2) 实时交易行行情 · 比价 · 工具站
>
> 零第三方依赖 · 纯 Python 标准库单文件后端 · PWA · 桌面浮窗

[在线演示](http://8.134.99.145:8787/) ｜ [演示视频](docs/demo.mp4) ｜ [桌面版下载](#桌面版) ｜ ⭐ [给个 Star](https://github.com/Mulberry-sse/aion2trade)

## 这是什么

Aion2trade 是一个自建的《永恒之塔2》交易行数据站：实时挂单行情、跨服基纳比价、
指数走势、打造/继承材料计算器、强化(+7)模拟器、主神祈願模拟器，另有配套桌面浮窗 (Tauri)，
打副本时挂在屏幕角落盯盘。

![主界面](docs/screenshots/01_主界面.png)

## 功能

- **挂单行情**：全物品 × 全 36 区服实时挂单明细，价格分布直方图
- **基纳比价**：各区服基纳兑换率对比 + 全服大盘走势（24h 涨跌）
- **指数走势**：全场均价指数 K 线，按时间桶聚合
- **打造计算器**：材料需求 × 实时市价 → 一键算成本
- **强化+7模拟器**：蒙特卡洛模拟强化预算（2 万次抽样，给出期望/中位/最欧/最非）
- **主神祈願模拟器**：圣杯/羊皮纸/指南针器物祈願造價蒙特卡洛模拟（谦卑/恳切/攀爬策略，祈願完成的卡牌可保存到账号）
- **账号体系**：注册/登录/邮箱验证码/找回密码/头像
- **管理后台**：用户管理、站点配置、广告位、日志、SMTP
- **PWA**：可安装到手机/桌面；**桌面浮窗**：轻量监控页 + 内嵌计算器

| 挂单行情 | 基纳比价 | 打造计算器 |
|---|---|---|
| ![挂单](docs/screenshots/02_挂单行情.png) | ![比价](docs/screenshots/03_基納比價.png) | ![打造](docs/screenshots/04_打造計算機.png) |

| 突7模拟器 | 模拟结果 | 桌面版 |
|---|---|---|
| ![突7](docs/screenshots/05_突7模擬器.png) | ![结果](docs/screenshots/06_模擬結果.png) | ![桌面版](docs/screenshots/07_桌面版工具頁.png) |

## 技术要点

- **后端零依赖**：整个服务端就是一个 Python 文件（外壳版约 1800 行），只用标准库
  `http.server` + `urllib`，`pip install` 一个包都不用，下载即跑
- **增量索引**：价格历史 CSV 由采集进程持续追加，服务端按文件 offset 增量跟读，
  内存里按 (物品, 区服) 建时间升序索引，查询只扫最近 N 天
- **兜底抓取**：上游接口被封时自动冷却、自动探测恢复，带负缓存与并发请求合并
- **前端单文件**：整站前端一个 HTML（含 ECharts），无构建步骤

## 开源边界（Open Core）

本站按「开放外壳、核心闭源」发布：

| 模块 | 状态 |
|---|---|
| HTTP 路由 / 静态服务 | ✅ 开源 |
| 账号体系（注册/登录/令牌/邮件验证码） | ✅ 开源 |
| 管理后台（用户/站点/广告/日志） | ✅ 开源 |
| 前端整站 + 浮窗页面 | ✅ 开源 |
| 行情索引引擎（`Index`：增量加载/聚合查询） | 🔒 商业版 |
| questlog.gg 区服映射与挂单对照 | 🔒 商业版 |
| 挂单兜底实时抓取（`_fb_*`：探测循环/冷却） | 🔒 商业版 |
| 基纳采集进程（`jina_scrape.py`） | 🔒 商业版 |
| 桌面版源码 | 🔒 商业版（提供安装包下载） |

开源版可以完整跑起路由、账号、后台与前端页面；依赖数据的 API 返回空数据
（响应里会带 `note: core not open-sourced` 提示）。

商业核心以三个独立代码块存放（`th_core_blocks.py`，不入库），运行
`python build_full.py` 即可把核心注入外壳版合成 `th_dashboard_full.py`
（部署用完整版，不入库）。

## 快速开始

```bash
cd server
python th_dashboard.py     # 需要 Python 3.8+，无第三方依赖
# 自动打开 http://127.0.0.1:8787
```

运行数据（价格 CSV、用户、配置）写入 `server/th_out/`，首次运行自动生成，
目录结构见 [`server/th_out/README.md`](server/th_out/README.md)，
CSV 表头样例见 [`docs/sample_price_history_all.csv`](docs/sample_price_history_all.csv)。

## 桌面版

桌面浮窗版（Windows, Tauri）：置顶小窗盯盘 + 打造计算器 + 突7模拟器。

> 安装包：[`desktop/Aion2trade_1.1.7_x64-setup.exe`](desktop/Aion2trade_1.1.7_x64-setup.exe)（v1.1.7，约 1.9 MB）
>
> 已安装的应用可在应用内检查在线升级（Tauri v2）

## 数据与致谢

- 游戏数据来源：Aion 2 官方交易行接口 / questlog.gg
- 图表：[Apache ECharts](https://echarts.apache.org/)
- 全区服（36 区 + 世界市场 + 兑换所）ID 映射表已内置于 `server/th_dashboard.py`

## License

[MIT](LICENSE)（外壳部分）；🔒 标记的商业版模块不在此许可范围内。
