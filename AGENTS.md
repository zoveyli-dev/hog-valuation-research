# 项目协作规范（AGENTS.md）

本仓库包含两个紧密联动的部分：**A/H 股生猪养殖头均估值看板（Web + Cloudflare Pages，工作日 16:35 自动更新）** 与 **本机 B 站每周五 18:00 自动发布脚本（`local_autopost/`）**。后续迭代请遵循以下约定。

## 1. 目录与数据流

- `fetch_hog_valuation.py`：核心数据抓取与估值计算脚本（零第三方依赖），生成：
  - `data.js`（前端直接加载）
  - `raw_snapshot.json`（原始行情、汇率、财报与计算结果快照）
  - `hog_valuation_data.csv`（表格导出快照）
- `index.html`：单文件静态看板前端，支持 `?shot=table&exclude=...` 纯净截图模式。
- `functions/api/quotes.js`：Cloudflare Pages Function，提供盘中实时行情刷新。
- `.github/workflows/update.yml`：工作日 16:35（北京时间）自动拉数并提交上述 3 个快照文件。
- `local_autopost/`：本机 B 站自动发布工具（依赖本机 Edge + Playwright）。

## 2. Git 与隐私红线

- **绝不提交**以下本地脚本与运行态/隐私文件（`local_autopost/` 整目录已在 `.gitignore` 中排除）：
  - `local_autopost/`（含自动发布脚本、`bilibili_edge_profile/` 登录态、`output/`、`logs/`、`posted_state.json`、`notify_config.json`）
- `data.js`、`raw_snapshot.json`、`hog_valuation_data.csv` 由 GitHub Actions 每日自动维护；本地运行 `daily_bilibili_post.py` 默认会在截图后自动 `git checkout --` 还原这三个文件，避免与远端产生合并冲突。

## 3. 估值与 B 站发布口径约定

- **默认覆盖标的**：13 家企业 / 15 行（牧原 A、牧原 H、牧原 A+H 合并、温氏、德康、巨星、神农、中粮家佳康、东瑞、京基智农、金新农、唐人神、新希望、天邦、万洲国际）。
- **B 站周报截图默认排除**：`002714.SZ+02714.HK`（A+H 合并牧原）、`02714.HK`（H 股牧原）与 `00288.HK`（万洲国际），保留 12 行核心养殖标的。
- **合规与安全底线**：B 站自动发布脚本遇到登录过期或人机验证（极验/Captcha）必须立即安全中止并告警，**严禁**尝试绕过人机验证。
- **免责声明**：看板页脚与 B 站动态正文均需保留「公开数据整理，仅作研究交流，不构成投资建议」提示。

## 4. 每月初销售简报更新 Checklist

每月初（通常 5–10 日）各上市猪企披露上月销售简报后：
1. 在 `fetch_hog_valuation.py` 中更新 `SALES_DATA`（月度出栏量、销售均价、仔猪占比、出栏均重等）。
2. 如公司有重大财务/重整/SOTP 变动（如季报/年报发布），同步核对资产负债表参数与 `build_post_text()` 中的风险标注文案。
3. 运行 `python fetch_hog_valuation.py --local`（或完整联网拉取）验证生成结果无异常。
4. 运行 `python local_autopost/daily_bilibili_post.py --dry-run` 检查 2x 截图与动态文案排版无误后，再提交推送。
