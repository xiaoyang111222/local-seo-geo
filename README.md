# local-seo-geo — SEO + GEO 合并技能包

以 GEO 为纲、SEO 为腿的站点优化技能包：确定性探针与分块打分（不出合成总分）→ FATAL 优先的 roast 修复 → proof-kb 证据内容 → 站外只起草不代发 → JSON 快照月度 delta 回归。默认零付费、零远程指令、PR 必审。

由 Aifeng 维护。设计综合自两个 MIT 开源项目（geo-seo-claude、Illyism/seo-skills）的实测评审，归属与逐项来源见 [NOTICE.md](NOTICE.md)，主控流程见 [SKILL.md](SKILL.md)。

## 结构

- `SKILL.md` — 薄主控（路由与硬规则）
- `scripts/` — fetch_page、citability_scorer（双字段补丁版）、llmstxt_generator、ai_probe、snapshot
- `data/ai-crawlers.json` — AI 爬虫单一事实源
- `references/` — 六组子文档（探针打分 / roast 修复 / 证据内容 / 站外起草 / watch 复盘 / 找词）
- `data/tool-links.example.json` — 找词组付费工具入口模板（可选增强，含推广链接声明与自购红线）
- `tests/smoke_test.py` — 零网络自测

## 试点

rankedaitool.com 10 页 4 周闭环进行中：基线已于 2026-11-30 建立（探针 14/14 全过，citability 均分 49.2–54.2，短板在答案段）。

---
Maintained by Aifeng, builder of [RankedAITool](https://rankedaitool.com) — independent AI tool pricing verification.
