#!/usr/bin/env python3
# snapshot.py — 本技能包新写（2026-11-29，2026-12-23 加固）：
# 把 ai_probe + citability + llms.txt 校验结果存为带日期与 URL 唯一标识的 JSON 快照，
# 并对同 URL 的两份快照输出 delta，供 watch 组做月度回归。
# 只比确定性字段（探针 pass/fail 与失败原因变化、citability average_all / average_top5 /
# 最优长度段数、llms.txt 校验字段），不生成任何合成总分。
"""
Usage (from repository root):
  python3 scripts/snapshot.py run <url> [--expect STR ...] [--out seo/snapshots/] \
      [--crawlers data/ai-crawlers.json] [--purpose search] [--tier 1] \
      [--timeout 15] [--overwrite]
  python3 scripts/snapshot.py diff old.json new.json
"""

import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ai_probe    # noqa: E402
import net_safety  # noqa: E402


def snapshot_filename(url, date_str):
    """Build a collision-free snapshot filename incorporating host, path slug, and URL hash."""
    parsed = net_safety.validate_scheme(url)
    host = parsed.netloc.replace(":", "_")
    raw_path = (parsed.path or "").strip("/")
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw_path).strip("-")[:40] or "root"
    url_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()[:6]
    return f"{date_str}-{host}-{slug}-{url_hash}.json"


def _has_module(name):
    return importlib.util.find_spec(name) is not None


def _compact_llms_summary(llms_data):
    """Extract deterministic summary fields from llmstxt_generator.validate_llmstxt()."""
    if "error" in llms_data:
        return {"error": llms_data["error"]}
    return {
        "url": llms_data.get("url"),
        "exists": llms_data.get("exists"),
        "format_valid": llms_data.get("format_valid"),
        "has_title": llms_data.get("has_title"),
        "has_description": llms_data.get("has_description"),
        "has_sections": llms_data.get("has_sections"),
        "has_links": llms_data.get("has_links"),
        "section_count": llms_data.get("section_count"),
        "link_count": llms_data.get("link_count"),
        "full_version_exists": (llms_data.get("full_version") or {}).get("exists"),
        "issues": llms_data.get("issues", []),
    }


def build_snapshot(
    url,
    expect=(),
    timeout=15,
    crawlers_path=None,
    purposes=None,
    tiers=None,
    delay=0.2,
):
    net_safety.validate_scheme(url)
    crawlers = ai_probe.load_crawlers(crawlers_path)
    crawlers = ai_probe.filter_crawlers(crawlers, purposes=purposes, tiers=tiers)
    probe_result = ai_probe.probe(
        [url], crawlers, expect=expect, timeout=timeout, delay=delay
    )

    # Citability check (without polluting stdout if optional deps are missing)
    if not (_has_module("requests") and _has_module("bs4")):
        citability = {
            "error": "citability deps missing (run: pip install -r requirements.txt)"
        }
        llms_txt = {
            "error": "llms_txt deps missing (run: pip install -r requirements.txt)"
        }
    else:
        try:
            import citability_scorer
            full = citability_scorer.analyze_page_citability(url, timeout=timeout)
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
        except Exception as e:  # pragma: no cover
            citability = {"error": str(e)}

        try:
            import llmstxt_generator
            llms_raw = llmstxt_generator.validate_llmstxt(url, timeout=timeout)
            llms_txt = _compact_llms_summary(llms_raw)
        except Exception as e:  # pragma: no cover
            llms_txt = {"error": str(e)}

    return {
        "created_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "url": url,
        "probe": probe_result,
        "citability": citability,
        "llms_txt": llms_txt,
    }


def diff_snapshots(old, new):
    old_url = old.get("url")
    new_url = new.get("url")
    if old_url and new_url and old_url != new_url:
        raise ValueError(
            f"Refusing to diff snapshots for different URLs: {old_url!r} vs {new_url!r}"
        )

    def probe_map(snap):
        return {
            (r["url"], r["crawler"]): r
            for r in snap.get("probe", {}).get("results", [])
        }

    om, nm = probe_map(old), probe_map(new)
    probe_delta = []
    probe_detail_changes = []
    for key in sorted(set(om) | set(nm)):
        old_row = om.get(key)
        new_row = nm.get(key)
        old_pass = old_row["pass"] if old_row is not None else None
        new_pass = new_row["pass"] if new_row is not None else None
        if old_pass != new_pass:
            probe_delta.append({
                "url": key[0],
                "crawler": key[1],
                "from": old_pass,
                "to": new_pass,
            })
        elif old_row is not None and new_row is not None:
            detail_diff = {}
            for field in ("robots_verdict", "http_status", "challenge", "fetch_error"):
                if old_row.get(field) != new_row.get(field):
                    detail_diff[field] = {
                        "from": old_row.get(field),
                        "to": new_row.get(field),
                    }
            if detail_diff:
                probe_detail_changes.append({
                    "url": key[0],
                    "crawler": key[1],
                    "pass": new_pass,
                    "changes": detail_diff,
                })

    cit_delta = {}
    oc, nc = old.get("citability") or {}, new.get("citability") or {}
    for field in (
        "average_all",
        "average_top5",
        "optimal_length_passages",
        "total_blocks_analyzed",
    ):
        if oc.get(field) != nc.get(field):
            cit_delta[field] = {
                "from": oc.get(field),
                "to": nc.get(field),
                "delta": (
                    None
                    if oc.get(field) is None or nc.get(field) is None
                    else round(nc[field] - oc[field], 2)
                ),
            }

    cit_errors = None
    if oc.get("error") is not None or nc.get("error") is not None:
        cit_errors = {"from": oc.get("error"), "to": nc.get("error")}

    llms_delta = {}
    ol, nl = old.get("llms_txt") or {}, new.get("llms_txt") or {}
    for field in ("exists", "format_valid", "section_count", "link_count", "error"):
        if ol.get(field) != nl.get(field):
            llms_delta[field] = {"from": ol.get(field), "to": nl.get(field)}

    out = {
        "url": new_url or old_url,
        "from_snapshot": old.get("created_at"),
        "to_snapshot": new.get("created_at"),
        "probe_changes": probe_delta,
        "citability_changes": cit_delta,
    }
    if probe_detail_changes:
        out["probe_detail_changes"] = probe_detail_changes
    if cit_errors is not None:
        out["citability_errors"] = cit_errors
    if llms_delta:
        out["llms_txt_changes"] = llms_delta
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="SEO/GEO snapshot + delta")
    sub = ap.add_subparsers(dest="cmd", required=True)

    run_p = sub.add_parser("run", help="Capture a dated snapshot for a URL")
    run_p.add_argument("url", help="Target http/https URL")
    run_p.add_argument("--expect", action="append", default=[])
    run_p.add_argument("--out", default="snapshots", help="Output directory")
    run_p.add_argument("--timeout", type=int, default=15)
    run_p.add_argument(
        "--crawlers",
        default=None,
        help="Path to data/ai-crawlers.json (default: repository data/ai-crawlers.json)",
    )
    run_p.add_argument(
        "--purpose",
        action="append",
        default=[],
        help="Filter crawlers by purpose (repeatable)",
    )
    run_p.add_argument(
        "--tier",
        action="append",
        type=int,
        default=[],
        help="Filter crawlers by tier (repeatable)",
    )
    run_p.add_argument(
        "--delay",
        type=float,
        default=0.2,
        help="Delay in seconds between probe requests (default: 0.2)",
    )
    run_p.add_argument(
        "--overwrite",
        action="store_true",
        help="Allow overwriting an existing snapshot file (disabled by default to protect history)",
    )

    diff_p = sub.add_parser("diff", help="Compute deterministic delta between two snapshots")
    diff_p.add_argument("old")
    diff_p.add_argument("new")
    args = ap.parse_args(argv)

    if args.cmd == "run":
        try:
            snap = build_snapshot(
                args.url,
                expect=args.expect,
                timeout=args.timeout,
                crawlers_path=args.crawlers,
                purposes=args.purpose,
                tiers=args.tier,
                delay=args.delay,
            )
            os.makedirs(args.out, exist_ok=True)
            date = snap["created_at"][:10]
            path = os.path.join(args.out, snapshot_filename(snap["url"], date))
            if os.path.exists(path) and not args.overwrite:
                print(
                    f"ERROR: Refusing to overwrite existing snapshot: {path} "
                    f"(pass --overwrite to replace)",
                    file=sys.stderr,
                )
                return 1
            with open(path, "w", encoding="utf-8") as f:
                json.dump(snap, f, indent=2, ensure_ascii=False)
                f.write("\n")
            print(path)
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
    else:
        try:
            with open(args.old, encoding="utf-8") as f:
                old = json.load(f)
            with open(args.new, encoding="utf-8") as f:
                new = json.load(f)
            print(json.dumps(diff_snapshots(old, new), indent=2, ensure_ascii=False))
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
