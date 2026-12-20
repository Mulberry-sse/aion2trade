# th_out/ 运行数据目录 (不入仓库)

采集进程 (商业版) 会向本目录写入:

| 文件 | 说明 |
|---|---|
| `price_history_all.csv` | 全物品×全区服价格历史 (采集进程增量写入, 服务端增量跟读) |
| `sales_latest.csv` | 最近一轮全市场挂单快照 |
| `users.json` | 注册用户 |
| `watchlist.json` | 关注列表 |
| `site_config.json` | 站点配置 (公告/轮播等) |
| `ads.json` / `ads/` | 广告位配置与素材 |
| `visits.json` | 访问统计 |

CSV 表头样例见 `docs/sample_*.csv`。
