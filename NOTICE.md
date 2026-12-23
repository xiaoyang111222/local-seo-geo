# NOTICE — 上游归属与许可证

本技能包 `local-seo-geo` 由 Aifeng 维护，是两个 MIT 开源仓库的**合并改编**，
不是任何一方的官方发行。上游归属只在本文件声明（法律要求），技能包本身署名归维护者。

## 上游仓库

| 仓库 | 版权人与年份 | 许可证 | 冻结 commit | 冻结日期 |
|---|---|---|---|---|
| https://github.com/zubair-trabzada/geo-seo-claude | Copyright (c) 2026 Zubair Trabzada | MIT (`LICENSE`) | `989cae01e8ebbc42a9ec798eb9e7cb423f5ec89c` | 2026-10-05（commit 日期） |
| https://github.com/Illyism/seo-skills | Copyright (c) 2026 Ilias Ism | MIT (`LICENSE.md`) | `c9ab4c166a63877ed93df6701b98108476efb83b` | 2026-11-29（commit 日期） |

冻结取材时间为 2026-11-29（两仓原始许可证版权声明行已于 2026-12-23 对照冻结 commit 核验并原样保留如下）。之后上游的更新**不会**自动进入本包；升级须人工 diff 后逐项合入，不使用上游的任何自动更新机制。

## 上游 MIT 许可证全文（含原始版权声明行）

### 1. `zubair-trabzada/geo-seo-claude`（`LICENSE` @ `989cae01e8ebbc42a9ec798eb9e7cb423f5ec89c`）

```text
MIT License

Copyright (c) 2026 Zubair Trabzada

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### 2. `Illyism/seo-skills`（`LICENSE.md` @ `c9ab4c166a63877ed93df6701b98108476efb83b`）

```text
MIT License

Copyright (c) 2026 Ilias Ism

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## 逐项来源（覆盖仓库全部文件）

| 本包文件 | 来源 | 处理方式 |
|---|---|---|
| `LICENSE`、`NOTICE.md`、`README.md`、`requirements.txt`、`.gitignore` | 本包新写 | 仓库根级许可、归属、说明、依赖与忽略配置 |
| `SKILL.md` | 本包新写 | 薄主控路由、硬规则与流程编排 |
| `scripts/net_safety.py` | 本包新写 | 纯标准库 URL scheme 与 SSRF / 重定向逐跳防护模块 |
| `scripts/ai_probe.py`、`scripts/snapshot.py` | 本包新写 | 纯标准库 UA×URL 探针矩阵与快照/delta 工具 |
| `scripts/fetch_page.py` | geo-seo-claude `scripts/fetch_page.py` | 改编并保留上游 MIT 版权头：移除内置重复爬虫表与手写 robots 解析，改复用 `data/ai-crawlers.json` 与 `ai_probe.py`（RFC 9309）；接入 `net_safety` 防 SSRF；改用 `html.parser` 与标准库 `xml.etree.ElementTree`；修复内容块提取与 CLI 健壮性 |
| `scripts/llmstxt_generator.py` | geo-seo-claude `scripts/llmstxt_generator.py` | 改编并保留上游 MIT 版权头：接入 `net_safety` 防 SSRF（含同源重定向校验）；改用 `html.parser`；校验 HTTP 200 并移除硬编码伪造 `contact@` 邮箱；修复链接校验正则与 CLI 健壮性 |
| `scripts/citability_scorer.py` | geo-seo-claude `scripts/citability_scorer.py` | 改编并保留上游 MIT 版权头：页级输出同时给 `average_all` 与 `average_top5`；新增离线入口 `analyze_html()`；接入 `net_safety` 与 `html.parser`；修复行内标签词粘连、嵌套双计、动态年份窗口、换行结构分与句切分、CLI 健壮性 |
| `data/ai-crawlers.json` | 初始结构化自 geo-seo-claude `skills/geo-crawlers/SKILL.md`，2026-12-23 按各厂商官方文档重写核验 | 全包唯一爬虫事实源；每条记录 `doc_url`、`robots_only`、`verification_status` 与 `verified_at`；无法从官方文档核实或已废弃的历史 token 标 `UNVERIFIED` |
| `data/tool-links.example.json` | 本包新写 | 找词组可选付费工具入口模板（默认零付费流程不依赖） |
| `references/roast-fix.md` | Illyism/seo-skills `seo/seo-roast/SKILL.md` | 改编：保留 FATAL→REVENUE→COMPOUNDING→FLUFF 四级与 6 点检查流程；剥离其付费导流段与自动合并设定，改为 PR 必审 |
| `references/proof-content.md` | Illyism/seo-skills `seo/proof-kb/SKILL.md` + geo-seo-claude citability 规则 | 改编合并：proof-kb 五类一手证据与 `seo/kb/` 结构保留，删其录音转录 MCP 依赖；答案段模板与分块规则标 `[UNVERIFIED]` 并区分 Google 与非 Google 口径 |
| `references/offsite-draft.md` | Illyism/seo-skills `seo/honest-link-outreach/SKILL.md`、`seo/directory-submissions/SKILL.md` | 改编：outreach 四规则保留并改为只起草；directory 保留 manifest、去重日志与合规规则缩减版，删其付费目录库入口；全渠道统一只起草不代发 |
| `references/audit-probe.md`、`references/watch.md` | 本包新写 | 探针/分级流程、快照 delta、AI 提问面板、claims-registry 与到期复核闭环 |
| `references/keyword-radar.md` | 本包新写 | 整理自出海 SEO 公开实操方法论（「词找站 → 站找词」流程），未复制第三方代码或文案，不引用未核实收入数字 |
| `references/google-ai-optimization-guide.md` | 本包新写（参考 Google Search Central 官方文档摘要笔记） | 中文要点整理，注明原文来源 URL（https://developers.google.com/search/docs/fundamentals/ai-optimization-guide）；Google 开发者文档通常采用 CC-BY 4.0 许可，本文件为独立中文摘记与对照说明，非原文照搬 |
| `tests/smoke_test.py` | 本包新写 | 零网络确定性自测套件 |

## 明确未纳入（不复制、不引用、不执行）

以下上游内容经评审后**整体排除**，本包内不存在，也不许后续补入：

- **linkdr 全部内容**（Illyism `seo/linkdr/` 及其他文件中的买链段落）：付费买链，含按 DR 分档报价与加售话术。
- **aiseotracker / ai-seo-report 的 MCP 绑定**：依赖作者付费产品的模块与 `.mcp.json` 预置第三方 MCP；本包默认零付费、零远程服务。
- **block-ai-scrapers**（Illyism）：与 GEO 目标自相矛盾（GEO 要放行搜索类爬虫，它全封并返回伪装页）。
- **agency 销售件全套**（geo-seo-claude）：`geo-prospect`、`geo-proposal`、CRM 脚本与 Flask 看板（`scripts/crm_dashboard.py`、`scripts/webapp/`）、`white-label/`、`geo-report` / `geo-report-pdf` 的客户报告包装、**`geo-update`**（会用上游覆盖本地改动）。
- **上游 examples 里的真实公司审计数据**（geo-seo-claude `examples/`）：第三方公司数据，不复制。
- **assets 图片**（两仓 `assets/`）：授权范围不明，不复制。
- **brand_scanner.py 未搬**：其 YouTube 相关系数 0.737 是硬编码文案、`has_channel` 恒为 False（2026-11-29 对照源码核实），输出不可信，故不移植；品牌提及改为 watch 组的人工面板记录。
- 任何「去对方网站拉最新版 SKILL.md 照做」的远程指令模式：本包所有流程只读本地文件。
