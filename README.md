# local-seo-geo — SEO + GEO 合并技能包

以 GEO 为纲、SEO 为腿的站点优化技能包：确定性探针与分块分析（不出合成总分）→ FATAL 优先的 roast 修复 → proof-kb 证据内容 → **全渠道站外只起草不代发** → JSON 快照月度 delta 回归。默认零付费、零远程指令、PR 必审。

由 Aifeng 维护。设计综合自两个 MIT 开源项目（`geo-seo-claude`、`Illyism/seo-skills`）的实测评审，上游版权声明与逐项来源见 [NOTICE.md](NOTICE.md)，主控流程见 [SKILL.md](SKILL.md)。

## 快速开始

环境要求：**Python 3.9+**（无需 `lxml` 原生编译依赖）。

```bash
# 1. 安装依赖（requests + beautifulsoup4）
pip install -r requirements.txt

# 2. 运行零网络确定性自测（全部通过输出 PASS）
python3 tests/smoke_test.py

# 3. 对单页跑搜索类 AI 爬虫探针示例（所有命令以仓库根目录为当前目录）
python3 scripts/ai_probe.py https://example.com/pricing \
  --expect "$29" --purpose search
```

> 接入 AI Agent 使用：将 [SKILL.md](SKILL.md) 作为技能入口，按需加载 `references/` 对应子文档；所有脚本均内置 `file://` 与内网/重定向 SSRF 拦截（`scripts/net_safety.py`）。

## 目录结构

- `SKILL.md` — 薄主控（六组模块路由、引擎口径附件索引与硬规则）
- `requirements.txt` — Python 依赖声明（`requests`、`beautifulsoup4`）
- `scripts/` — 确定性脚本：
  - `ai_probe.py` — UA × URL 探针矩阵（RFC 9309 robots 判定含 query string、质询检测、正文 SSR 关键串、`--purpose`/`--tier`/`--delay`）
  - `fetch_page.py` — 页面抓取（HTML / meta / canonical / JSON-LD / 全页与正文内链）、`robots`（复用 `ai_probe.py` 与 `data/ai-crawlers.json`）、`llms`、`sitemap`、`blocks`
  - `citability_scorer.py` — 英文分块 citability 启发式打分（输出 `average_all` + `average_top5`，含离线入口 `analyze_html()`）
  - `llmstxt_generator.py` — `llms.txt` 校验与起草（不编造联系邮箱）
  - `snapshot.py` — 按 URL 唯一命名落盘快照（含探针、citability、`llms.txt` 校验，默认防覆盖）与同 URL delta 对比
  - `net_safety.py` — 公共 URL scheme 与 SSRF / 重定向逐跳校验模块
- `data/ai-crawlers.json` — 全包唯一的 AI 爬虫事实源（2026-12-23 按厂商官方文档逐条核验，注明 `doc_url` / `robots_only` / `verified_at`，无法核实的历史 token 标 `UNVERIFIED`）
- `data/tool-links.example.json` — 找词组可选付费工具入口模板（复制为被 `.gitignore` 忽略的 `data/tool-links.json` 自定义；默认零付费流程不依赖它）
- `references/` — 7 份参考文档：
  - 六组工作流子文档：`audit-probe.md`（探针打分）、`roast-fix.md`（roast 修复）、`proof-content.md`（证据内容）、`offsite-draft.md`（站外起草）、`watch.md`（watch 复盘）、`keyword-radar.md`（找词）
  - 引擎口径参考附件：`google-ai-optimization-guide.md`（Google Search AI 功能官方口径与辟谣要点）
- `tests/smoke_test.py` — 零网络确定性自测套件
- `NOTICE.md` / `LICENSE` — 上游 MIT 版权声明原文、逐项来源与本包 MIT 许可

## 推广链接披露

本包全部核心流程默认**零付费**，不依赖任何付费工具或链接。可选模板文件 `data/tool-links.example.json` 中的部分工具入口（Semrush、SE Ranking）默认指向维护者站点 `rankedaitool.com` 的工具评测页，评测页内可能包含站内 `/out/` 推广/联盟跳转链接。使用者可按需将其复制为 `data/tool-links.json` 替换为自己的链接，或直接删除/忽略该文件，流程不受影响。

## 试点

维护者自有英文站试点案例：`rankedaitool.com` 与 `answerindex.org` 用于验证本包的 SEO/GEO 审计、修复与月度复盘流程。

---
Maintained by Aifeng, builder of [RankedAITool](https://rankedaitool.com) — independent AI tool pricing verification.
