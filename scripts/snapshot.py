#!/usr/bin/env python3
# snapshot.py — 本技能包新写（2026-11-29）：把 ai_probe + citability 结果存为
# 带日期的 JSON 快照，并对两份快照输出 delta，供 watch 组做月度回归。
# 只比确定性字段（探针 pass/fail、citability average_all / average_top5、
# 最优长度段数），不生成任何合成总分。
"""
Usage:
  python3 snapshot.py run <url> [--expect STR ...] [--out snapshots/]
  python3 snapshot.py diff old.json new.json
"""

import argparse
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ai_probe  # noqa: E402


def build_snapshot(url, expect=(), timeout=15, crawlers_path=None):
    if crawlers_path is None:
        crawlers_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "..", "data", "ai-crawlers.json")
    crawlers = ai_probe.load_crawlers(crawlers_path)
    probe = ai_probe.probe([url], crawlers, expect=expect, timeout=timeout)
    citability = None
    try:
        import citability_scorer
        full = citability_scorer.analyze_page_citability(url)
        if "error" in full:
            citability = {"error": full["error"]}
        else:
            citability = {
                "average_all": full.get("average_all"),
                "average_top5": full.get("average_top5"),
                "optimal_length_passages": full.get("optimal_length_passages"),
                "total_blocks_analyzed": full.get("total_blocks_analyzed"),
                "grade_distribution": full.get("grade_distribution"),
            }
    except SystemExit:
        citability = {"error": "citability deps missing (requests/bs4)"}
    except Exception as e:  # pragma: no cover
        citability = {"error": str(e)}
    return {
        "created_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "url": url,
        "probe": probe,
        "citability": citability,
    }


def diff_snapshots(old, new):
    def probe_map(snap):
        return {(r["url"], r["crawler"]): r["pass"]
                for r in snap.get("probe", {}).get("results", [])}

    om, nm = probe_map(old), probe_map(new)
    probe_delta = []
    for key in sorted(set(om) | set(nm)):
        if om.get(key) != nm.get(key):
            probe_delta.append({"url": key[0], "crawler": key[1],
                                "from": om.get(key), "to": nm.get(key)})
    cit_delta = {}
    oc, nc = old.get("citability") or {}, new.get("citability") or {}
    for field in ("average_all", "average_top5",
                  "optimal_length_passages", "total_blocks_analyzed"):
        if oc.get(field) != nc.get(field):
            cit_delta[field] = {"from": oc.get(field), "to": nc.get(field),
                                "delta": (None if oc.get(field) is None
                                          or nc.get(field) is None
                                          else round(nc[field] - oc[field], 2))}
    return {
        "url": new.get("url", old.get("url")),
        "from_snapshot": old.get("created_at"),
        "to_snapshot": new.get("created_at"),
        "probe_changes": probe_delta,
        "citability_changes": cit_delta,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="SEO/GEO snapshot + delta")
    sub = ap.add_subparsers(dest="cmd", required=True)
    run_p = sub.add_parser("run")
    run_p.add_argument("url")
    run_p.add_argument("--expect", action="append", default=[])
    run_p.add_argument("--out", default="snapshots")
    run_p.add_argument("--timeout", type=int, default=15)
    diff_p = sub.add_parser("diff")
    diff_p.add_argument("old")
    diff_p.add_argument("new")
    args = ap.parse_args(argv)

    if args.cmd == "run":
        snap = build_snapshot(args.url, expect=args.expect, timeout=args.timeout)
        os.makedirs(args.out, exist_ok=True)
        host = snap["url"].split("://", 1)[-1].split("/", 1)[0].replace(":", "_")
        date = snap["created_at"][:10]
        path = os.path.join(args.out, f"{date}-{host}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(snap, f, indent=2, ensure_ascii=False)
        print(path)
    else:
        with open(args.old, encoding="utf-8") as f:
            old = json.load(f)
        with open(args.new, encoding="utf-8") as f:
            new = json.load(f)
        print(json.dumps(diff_snapshots(old, new), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
