# A/H 股生猪养殖企业头均市值与头均 EV 调研看板

纯静态、可溯源的 A/H 股生猪养殖估值调研网页，覆盖 **牧原股份（A/H 分别计算 + A+H 合并参考）**、**巨星农牧**、**中粮家佳康**、**东瑞股份**、**唐人神**。

## 核心功能

- **生猪养殖业务对应市值**：默认 SOTP 扣除非生猪业务估值（支持切换「营收占比」或「原总市值对照」并自定义扣减额）。
- **多口径头均估值**：支持 `TTM`、`2026年化`、`2025全年` 及 `2027E` 切换，自由开关 `EV` 相关列与图表。
- **2027 三档情景与利润/PE 测算**：内置 `保守（26年化）` / `中性` / `上限（设计满产）` 三档出栏、成本、卖价联动预设，支持 `表内自定` 开关、逐企微调及 `13–17 元/kg` PE 敏感性矩阵。
- **自由筛选与排序**：多选标的筛选、全表头三态排序、左右固定列、全数据溯源弹窗与 CSV 导出。

## 本地更新数据

脚本仅依赖 Python 3 标准库（零第三方包）：

```bash
# 联网拉取最新行情、汇率、资产负债表与主营分部，并重建 data.js / raw_snapshot.json / CSV
python fetch_hog_valuation.py

# 仅修改了测算假设，复用当前行情/财报快照秒级重建前端数据
python fetch_hog_valuation.py --local
```

## 公开部署（GitHub + Cloudflare Pages / 腾讯 EdgeOne Pages）

1. 将本仓库推送到 GitHub（公开或私有均可）。
2. 在 **Cloudflare Pages**（或 **腾讯 EdgeOne Pages**）中连接该 GitHub 仓库：
   - **Framework preset**：None
   - **Build command**：留空
   - **Build output directory**：`.`（或留空，指向仓库根目录）
3. 仓库自带 `.github/workflows/update.yml`，每个交易日 **16:35（北京时间）** 自动拉取收盘数据并提交，托管平台会自动重新部署公开网页。
4. 每月初上市公司发布新一期月度销售简报后，更新 `fetch_hog_valuation.py` 中的 `SALES_DATA` 并推送即可。

> 免责声明：数据仅供个人研究与学习交流，不构成任何投资建议。
