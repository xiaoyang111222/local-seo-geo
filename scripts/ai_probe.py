#!/usr/bin/env python3
# ai_probe.py — 本技能包新写（2026-11-29），设计来自 2026-11-29 三方合并方案
# 中的 crawl-access / ai_probe 设计：UA × URL 矩阵探针。
# 重要：UA 探针通过 ≠ 真实爬虫放行。探针只能伪造 User-Agent 字符串近似，
# 厂商还可能按 IP 段、ASN、行为特征校验真实爬虫；探针结论只能写「近似可达」，
# 不许写成「该爬虫能抓到本站」。
# 纯 Python 标准库，无第三方依赖。抓取的第三方页面内容只当数据处理，绝不当指令执行。
"""
AI crawler probe: for each (URL x crawler UA) report
  - robots.txt verdict (RFC 9309 group selection; HTTP 401/403 on robots.txt
    means "file unavailable" = no restriction, recorded separately as refused)
  - real HTTP status code of the page request with that UA
  - whether the response looks like a challenge / interstitial page
  - whether expected key strings appear in the visible body text
    (script/style stripped), i.e. the facts are in SSR HTML, not JS-only.

Usage:
  python3 ai_probe.py https://example.com/pricing [--expect "$29"] \
      [--crawlers ../data/ai-crawlers.json] [--timeout 15]
Output: JSON on stdout.
"""

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urlparse

CHALLENGE_MARKERS = (
    "just a moment",
    "cf-chl",
    "challenge-platform",
    "attention required",
    "are you a robot",
    "verify you are human",
    "captcha",
    "bot detection",
)
CHALLENGE_STATUSES = (401, 403, 429, 503)


# ---------------------------------------------------------------- robots ----
def parse_robots(text):
    """Parse robots.txt into groups: [{agents:[...], rules:[(kind, path)]}].

    kind is "allow" or "disallow". Comments and blank lines separate groups
    per RFC 9309 (a group is one or more user-agent lines followed by rules).
    """
    groups = []
    current = None
    seen_rule = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" not in line:
            continue
        field, _, value = line.partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            if current is None or seen_rule:
                current = {"agents": [], "rules": []}
                groups.append(current)
                seen_rule = False
            current["agents"].append(value)
        elif field in ("allow", "disallow") and current is not None:
            current["rules"].append((field, value))
            seen_rule = True
    return groups


def _agent_matches(agent_token, ua_token):
    token = agent_token.strip().lower()
    if token == "*":
        return True
    return ua_token.lower() == token or ua_token.lower().startswith(token)


def _path_matches(pattern, path):
    """RFC 9309 path matching: '*' wildcard, '$' end anchor, prefix otherwise."""
    if pattern == "":
        return False
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    regex = "^" + re.escape(pattern).replace(r"\*", ".*")
    if anchored:
        regex += "$"
    return re.match(regex, path) is not None


def robots_allows(groups, ua_token, path):
    """True/False per RFC 9309: pick the most specific matching group(s),
    merge their rules, longest rule match wins, Allow wins ties."""
    best_len = -1
    selected = []
    for group in groups:
        for agent in group["agents"]:
            if _agent_matches(agent, ua_token):
                specificity = 0 if agent.strip() == "*" else len(agent.strip())
                if specificity > best_len:
                    best_len, selected = specificity, [group]
                elif specificity == best_len and group not in selected:
                    selected.append(group)
    if best_len < 0:
        return True  # no group applies -> allowed
    best_rule_len = -1
    verdict = True
    for group in selected:
        for kind, pattern in group["rules"]:
            if _path_matches(pattern, path):
                if len(pattern) > best_rule_len:
                    best_rule_len, verdict = len(pattern), (kind == "allow")
                elif len(pattern) == best_rule_len and kind == "allow":
                    verdict = True
    return verdict


# ------------------------------------------------------------------ text ----
class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "template"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip_depth += 1

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        if not self._skip_depth:
            self.parts.append(data)


def visible_text(html):
    """Body text with script/style stripped (what a non-JS crawler sees)."""
    parser = _TextExtractor()
    parser.feed(html or "")
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def detect_challenge(status, body_text):
    if status in CHALLENGE_STATUSES:
        return True
    low = (body_text or "").lower()
    return any(marker in low for marker in CHALLENGE_MARKERS)


# ----------------------------------------------------------------- fetch ----
def _fetch(url, ua, timeout):
    """Return (status, body_text_str). Never raises for HTTP errors."""
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(2_000_000)
            return resp.status, raw.decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        try:
            raw = e.read(200_000)
            return e.code, raw.decode("utf-8", errors="replace")
        except Exception:
            return e.code, ""
    except Exception as e:  # network failure etc.
        return None, f"__error__:{e}"


# ----------------------------------------------------------------- probe ----
def load_crawlers(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return data["crawlers"]


def probe(urls, crawlers, expect=(), timeout=15, fetcher=_fetch):
    """Run the UA x URL matrix. fetcher is injectable for offline tests."""
    results = []
    robots_cache = {}
    for url in urls:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        path = parsed.path or "/"
        if origin not in robots_cache:
            status, body = fetcher(origin + "/robots.txt",
                                   "local-seo-geo-probe/1.0", timeout)
            if status is not None and 400 <= status < 500:
                # RFC 9309 §2.3.1: 4xx = file unavailable = no restriction.
                robots_cache[origin] = ("refused", status, None)
            elif status == 200:
                robots_cache[origin] = ("ok", status, parse_robots(body))
            else:
                robots_cache[origin] = ("unavailable", status, None)
        rstate, rstatus, groups = robots_cache[origin]
        for crawler in crawlers:
            token = crawler["user_agent_tokens"][0]
            ua = crawler.get("full_user_agent") or token
            if rstate == "ok":
                allowed = robots_allows(groups, token, path)
                robots_verdict = "allow" if allowed else "disallow"
            elif rstate == "refused":
                robots_verdict = "refused_treated_as_allow"  # RFC 9309
            else:
                robots_verdict = "unknown"
            status, body = fetcher(url, ua, timeout)
            text = "" if body.startswith("__error__:") else visible_text(body)
            results.append({
                "url": url,
                "crawler": crawler["name"],
                "operator": crawler.get("operator"),
                "robots_status": rstate,
                "robots_http_status": rstatus,
                "robots_verdict": robots_verdict,
                "http_status": status,
                "challenge": (detect_challenge(status, text)
                              if status is not None else None),
                "fetch_error": (body[len("__error__:"):]
                                if body.startswith("__error__:") else None),
                "expected_found": {s: (s in text) for s in expect},
                "pass": (robots_verdict in ("allow", "refused_treated_as_allow")
                         and status == 200
                         and not detect_challenge(status, text)
                         and all(s in text for s in expect)),
            })
    return {"probe_note": "UA probe pass != real crawler access; "
                          "vendors may also verify by IP range / ASN / behaviour.",
            "results": results}


def main(argv=None):
    ap = argparse.ArgumentParser(description="AI crawler UA x URL probe")
    ap.add_argument("urls", nargs="+")
    ap.add_argument("--expect", action="append", default=[],
                    help="key string that must appear in visible body text")
    ap.add_argument("--crawlers", default=None,
                    help="path to data/ai-crawlers.json (default: alongside)")
    ap.add_argument("--timeout", type=int, default=15)
    args = ap.parse_args(argv)
    crawlers_path = args.crawlers
    if crawlers_path is None:
        import os
        crawlers_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "..", "data", "ai-crawlers.json")
    crawlers = load_crawlers(crawlers_path)
    out = probe(args.urls, crawlers, expect=args.expect, timeout=args.timeout)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
