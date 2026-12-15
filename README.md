# A/H 股生猪养殖企业头均市值与头均 EV 调研看板

纯静态、可溯源的 A/H 股生猪养殖估值调研网页与每周五盘后 B 站自动发布工具，共覆盖 **10 家上市猪企 / 12 行口径**：

- **牧原股份**（`002714.SZ` A 股、`02714.HK` H 股、以及 `002714.SZ+02714.HK` A+H 合并参考）
- **温氏股份**（`300498.SZ`）
- **德康农牧**（`02419.HK`）
- **巨星农牧**（`603477.SH`）
- **中粮家佳康**（`01610.HK`）
- **东瑞股份**（`001201.SZ`）
- **唐人神**（`002567.SZ`）
- **新希望**（`000876.SZ`）
- **天邦食品**（`002124.SZ`）
- **万洲国际**（`00288.HK`，屠宰/肉制品为主，对照参考）

在线站点：<https://hog-valuation-research.pages.dev/>

## 核心功能

- **生猪业务对应市值（SOTP）**：默认扣除非生猪业务估值（支持切换「营收占比」或「原总市值对照」并自定义扣减额）。
- **多口径头均估值**：支持 `TTM`、`2026年化`、`2025全年` 及 `2027E` 切换，自由开关 `EV` 相关列与图表。
- **盘中实时刷新**：内置 Cloudflare Pages Function（`functions/api/quotes.js`），支持盘中一键拉取最新股价与汇率重算估值。
- **2027 独立测算页签**：内置 `保守（26年化）` / `中性` / `上限（设计满产）` 三档出栏、成本、卖价联动预设，结合近 3 个月平滑出栏均重模型，支持逐企微调与 `13–17 元/kg` PE 敏感性矩阵。
- **自由筛选与截图模式**：多选标的筛选、全表头三态排序、左右固定列、全数据溯源弹窗、CSV 导出；支持 URL 参数 `?shot=table&exclude=...` 进入纯净表格截图模式。

## 本地更新数据

数据抓取脚本仅依赖 Python 3 标准库（零第三方包）：

```bash
# 联网拉取最新行情、汇率、资产负债表与主营分部，并重建 data.js / raw_snapshot.json / CSV
python fetch_hog_valuation.py

# 仅修改了测算假设，复用当前行情/财报快照秒级重建前端数据
python fetch_hog_valuation.py --local
```

## 公开部署（GitHub Actions + Cloudflare Pages）

1. 仓库连接至 **Cloudflare Pages**（Framework preset：`None`，Build command：留空，Build output directory：`.`，自动启用 `functions/api/quotes.js`）。
2. [.github/workflows/update.yml](.github/workflows/update.yml) 在每个工作日 **16:35（北京时间）** 自动拉取收盘数据并提交 `data.js`、`raw_snapshot.json`、`hog_valuation_data.csv`，触发 Cloudflare Pages 自动重部署。
3. 每月初上市公司发布新一期月度销售简报后，更新 `fetch_hog_valuation.py` 中的 `SALES_DATA` 并推送即可。

## 本地 B 站每周五 18:00 自动发布（`local_autopost/`）

通过本机 Edge + Playwright 持久化登录态自动生成 2x 高清表格截图（默认排除 `A+H 合并牧原` 与 `万洲国际`）并发布周报图文动态：

- `1_首次扫码登录B站.bat`：首次扫码登录并保存本机 Edge 会话（`bilibili_edge_profile/` 已被 `.gitignore` 忽略，绝不入库）。
- `2_试跑生成截图与文案(不发布).bat`：执行 `--dry-run`，仅在 `local_autopost/output/` 生成截图与配文预览。
- `3_立即手动发布一条动态.bat`：可见窗口执行 `--post --visible`。
- `4_管理每天18点定时任务.bat`：安装/查看/删除 Windows 计划任务 `HogValuationDailyBilibiliPost`。

内置保护机制：
- **防重发与休市跳过**：通过 `posted_state.json` 防止当日重复发布，并根据行情快照日期自动跳过周末及法定节假日休市（需要强制发布可加 `--force`）。
- **保持 Git 工作区干净**：拉数并截图后自动还原被 Git 追踪的根目录快照文件，避免与 GitHub Actions 自动提交冲突（需要保留本地数据时可加 `--keep-data`）。
- **失败提醒与旧文件清理**：执行异常时弹出 Windows 桌面气泡提醒（也支持环境变量 `AUTOPOST_WEBHOOK_URL` 或 `local_autopost/notify_config.json` 配置 Webhook），并自动清理超过 30 天的历史截图与异常现场图。

> 免责声明：数据仅供个人研究与学习交流，不构成任何投资建议。
