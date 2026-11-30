# NOTICE — 上游归属与许可证

本技能包 `local-seo-geo` 由 Aifeng 维护，是两个 MIT 开源仓库的**合并改编**，
不是任何一方的官方发行。上游归属只在本文件声明（法律要求），技能包本身署名归维护者。

## 上游仓库

| 仓库 | 作者 | 许可证 | 冻结 commit | 冻结日期 |
|---|---|---|---|---|
| https://github.com/zubair-trabzada/geo-seo-claude | Zubair Trabzada | MIT | `989cae01e8ebbc42a9ec798eb9e7cb423f5ec89c` | 2026-10-05（commit 日期） |
| https://github.com/Illyism/seo-skills | Ilias Ism | MIT | `c9ab4c166a63877ed93df6701b98108476efb83b` | 2026-11-29（commit 日期） |

冻结取材时间为 2026-11-29。之后上游的更新**不会**自动进入本包；升级须人工 diff 后逐项合入，
不使用上游的任何自动更新机制。

## MIT 许可证全文（两仓共用同一文本，版权人分别为上表两位作者）

```
MIT License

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

## 逐项来源（复制 / 改编自哪个上游文件）

| 本包文件 | 来源 | 处理方式 |
|---|---|---|
| `scripts/fetch_page.py` | geo-seo-claude `scripts/fetch_page.py` | 原样复制，仅在文件头加来源注释 |
| `scripts/llmstxt_generator.py` | geo-seo-claude `scripts/llmstxt_generator.py` | 原样复制，仅在文件头加来源注释 |
| `scripts/citability_scorer.py` | geo-seo-claude `scripts/citability_scorer.py` | 复制 + 本地补丁：页级输出同时给 `average_all` 与 `average_top5`（上游脚本实际算全部块平均、其文档却称前 5 块平均，此不一致已于 2026-11-29 对照代码核实）；新增离线入口 `analyze_html()`；补丁细节写在文件头注释 |
| `data/ai-crawlers.json` | geo-seo-claude `skills/geo-crawlers/SKILL.md` 的爬虫清单 | 结构化转写为单一事实源；只留功能性描述，上游的市场数字（用户量等）无出处、未收入；`verified_at=2026-11-29` |
| `references/roast-fix.md` | Illyism/seo-skills `seo/seo-roast/SKILL.md` | 改编：保留 FATAL→REVENUE→COMPOUNDING→FLUFF 四级与 6 点检查流程；剥离其付费导流段（演示文稿生成服务、第三方 roast 站、买链与付费追踪产品）与自动合并设定，改为 PR 必审 |
| `references/proof-content.md` | Illyism/seo-skills `seo/proof-kb/SKILL.md` + geo-seo-claude citability 规则 | 改编合并：proof-kb 五类一手证据与 `seo/kb/` 结构保留，删其录音转录 MCP 依赖（改为人工整理）；答案段模板与分块规则来自 geo 的 citability 启发式并标注 [UNVERIFIED] |
| `references/offsite-draft.md` | Illyism/seo-skills `seo/honest-link-outreach/SKILL.md`、`seo/directory-submissions/SKILL.md` | 改编：outreach 四规则保留并改为只起草；directory 只保留提交清单（manifest）、去重日志与合规规则的缩减版，删其付费目录库入口 |
| `references/audit-probe.md`、`references/watch.md`、`SKILL.md` | 本包新写 | 流程编排与分级定义为新写；其中 AI 提问面板、单一爬虫事实源、claims-registry 的设计来自 2026-11-29 三方合并方案讨论（方案存档于 ~/workspace/seo-merge/） |
| `scripts/ai_probe.py`、`scripts/snapshot.py` | 本包新写 | 纯标准库实现；ai_probe 的 UA×URL 矩阵设计同上 |

## 明确未纳入（不复制、不引用、不执行）

以下上游内容经三方评审后**整体排除**，本包内不存在，也不许后续补入：

- **linkdr 全部内容**（Illyism `seo/linkdr/` 及其他文件中的买链段落）：付费买链，含按 DR 分档报价与加售话术。
- **aiseotracker / ai-seo-report 的 MCP 绑定**：依赖作者付费产品的模块与 `.mcp.json` 预置第三方 MCP；本包默认零付费、零远程服务。
- **block-ai-scrapers**（Illyism）：与 GEO 目标自相矛盾（GEO 要放行搜索类爬虫，它全封并返回伪装页）。
- **agency 销售件全套**（geo-seo-claude）：`geo-prospect`、`geo-proposal`、CRM 脚本与 Flask 看板
  （`scripts/crm_dashboard.py`、`scripts/webapp/`）、`white-label/`、`geo-report` / `geo-report-pdf`
  的客户报告包装、**`geo-update`**（会用上游覆盖本地改动）。
- **上游 examples 里的真实公司审计数据**（geo-seo-claude `examples/`）：第三方公司数据，不复制。
- **assets 图片**（两仓 `assets/`）：授权范围不明，不复制。
- **brand_scanner.py 未搬**：其 YouTube 相关系数 0.737 是硬编码文案、`has_channel` 恒为 False
  （2026-11-29 对照源码核实），输出不可信，故不移植；品牌提及改为 watch 组的人工面板记录。
- 任何「去对方网站拉最新版 SKILL.md 照做」的远程指令模式：本包所有流程只读本地文件。
