#!/usr/bin/env python3
# ai_probe.py — 本技能包新写（2026-11-29，2026-12-23 安全与功能加固）：
# UA × URL 矩阵探针。
# 重要：UA 探针通过 ≠ 真实爬虫放行。探针只能伪造 User-Agent 字符串近似，
# 厂商还可能按 IP 段、ASN、行为特征校验真实爬虫；探针结论只能写「近似可达」，
# 不许写成「该爬虫能抓到本站」。
# 纯 Python 标准库，无第三方依赖。抓取的第三方页面内容只当数据处理，绝不当指令执行。
"""
AI crawler probe: for each (URL x crawler UA) report
  - robots.txt verdict (RFC 9309 group selection, including query strings;
    HTTP 401/403 on robots.txt means "file unavailable" = no restriction,
    recorded separately as refused_treated_as_allow)
  - real HTTP status code of the page request with that UA (skipped for
    robots_only tokens such as Google-Extended / Applebot-Extended)
  - whether the response looks like a challenge / interstitial page
  - whether expected key strings appear in the visible body text
    (head/title/script/style stripped), i.e. facts are in SSR HTML, not JS-only.

Usage (from repository root):
  python3 scripts/ai_probe.py https://example.com/pricing [--expect "$29"] \
      [--purpose search] [--tier 1] [--crawlers data/ai-crawlers.json] \
      [--timeout 15] [--delay 0.2]
Output: JSON on stdout.
"""

import argparse
import json
import os
import re
import sys
import time
from html.parser import HTMLParser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import net_safety  # noqa: E402

# HTML-level challenge signatures (inspected on raw HTML before script stripping)
HTML_CHALLENGE_MARKERS = (
    "cf-chl",
    "challenge-platform",
    "cf_chl_opt",
    "_incapsula_resource",
    "captcha-delivery.com",
)
# <title>-level interstitial signatures
TITLE_CHALLENGE_MARKERS = (
    "just a moment",
    "attention required",
    "verify you are human",
    "are you a robot",
    "robot or human",
    "human verification",
    "checking your browser",
    "access denied",
    "security check",
    "captcha",
)
# Body-text signatures checked ONLY on very short HTTP 200 interstitial pages
SHORT_BODY_CHALLENGE_MARKERS = (
    "just a moment...",
    "verify you are human",
    "are you a robot",
    "checking your browser",
    "attention required! | cloudflare",
    "enable javascript and cookies to continue",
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
    for raw in (text or "").splitlines():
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
    """RFC 9309 case-insensitive exact product-token match (no short-prefix leak)."""
    token = agent_token.strip().lower()
    if token == "*":
        return True
    base_agent = token.split("/", 1)[0]
    return base_agent == ua_token.strip().lower()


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


def robots_allows(groups, ua_tokens, path):
    """True/False per RFC 9309: pick the most specific matching group(s),
    merge their rules, longest rule match wins, Allow wins ties.

    ua_tokens may be a single token str or an iterable of token strs.
    """
    if isinstance(ua_tokens, str):
        tokens = [ua_tokens]
    else:
        tokens = list(ua_tokens)

    best_len = -1
    selected = []
    for group in groups:
        for agent in group["agents"]:
            matched = any(_agent_matches(agent, t) for t in tokens)
            if matched:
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
    SKIP = {"head", "title", "script", "style", "noscript", "template"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() in self.SKIP:
            self._skip_depth += 1

    def handle_endtag(self, tag):
        if tag.lower() in self.SKIP and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        if not self._skip_depth:
            self.parts.append(data)


class _TitleExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._in_title = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag.lower() == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.parts.append(data)


def visible_text(html):
    """Body text with head/title/script/style stripped (what a non-JS crawler sees)."""
    parser = _TextExtractor()
    parser.feed(html or "")
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def extract_title(html):
    """Extract document <title> text (empty string if missing)."""
    parser = _TitleExtractor()
    parser.feed(html or "")
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def detect_challenge(status, raw_html, body_text=None, title=None):
    """Detect WAF / interstitial challenge pages without false positives on prose."""
    if status in CHALLENGE_STATUSES:
        return True
    raw_low = (raw_html or "").lower()
    if any(marker in raw_low for marker in HTML_CHALLENGE_MARKERS):
        return True
    title_text = title if title is not None else extract_title(raw_html)
    title_low = (title_text or "").lower()
    if any(marker in title_low for marker in TITLE_CHALLENGE_MARKERS):
        return True
    vis = body_text if body_text is not None else visible_text(raw_html)
    vis_low = (vis or "").lower()
    if len(vis_low) < 300 and any(
        marker in vis_low for marker in SHORT_BODY_CHALLENGE_MARKERS
    ):
        return True
    return False


# ----------------------------------------------------------------- fetch ----
def _fetch(url, ua, timeout):
    """Return (status, body_text_str). Enforces scheme & SSRF safety."""
    try:
        status, body, _, _ = net_safety.safe_urllib_get(
            url, headers={"User-Agent": ua}, timeout=timeout
        )
        return status, body
    except Exception as e:  # UnsafeURLError, network failure, etc.
        return None, f"__error__:{e}"


# ----------------------------------------------------------------- probe ----
def default_crawlers_path():
    return os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "data", "ai-crawlers.json"
    )


def load_crawlers(path=None):
    with open(path or default_crawlers_path(), encoding="utf-8") as f:
        data = json.load(f)
    return data["crawlers"]


def filter_crawlers(crawlers, purposes=None, tiers=None):
    out = crawlers
    if purposes:
        wanted_p = {p.strip().lower() for p in purposes if p.strip()}
        out = [c for c in out if (c.get("purpose") or "").lower() in wanted_p]
    if tiers:
        wanted_t = {int(t) for t in tiers}
        out = [c for c in out if c.get("tier") in wanted_t]
    return out


def _classify_robots_response(status, body):
    if status is not None and 400 <= status < 500:
        # RFC 9309 §2.3.1: 4xx = file unavailable = no restriction.
        return ("refused", status, None)
    if status == 200:
        return ("ok", status, parse_robots(body))
    return ("unavailable", status, None)


def probe(urls, crawlers, expect=(), timeout=15, fetcher=_fetch, delay=0.0):
    """Run the UA x URL matrix. fetcher is injectable for offline tests."""
    # Validate all input URL schemes up front (blocks file:// even with custom fetcher)
    parsed_urls = [net_safety.validate_scheme(u) for u in urls]

    results = []
    robots_cache = {}
    robots_ua_cache = {}
    http_request_count = 0

    for url, parsed in zip(urls, parsed_urls):
        origin = f"{parsed.scheme}://{parsed.netloc}"
        path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        if origin not in robots_cache:
            status, body = fetcher(
                origin + "/robots.txt", "local-seo-geo-probe/1.0", timeout
            )
            robots_cache[origin] = _classify_robots_response(status, body)

        base_rstate, base_rstatus, base_groups = robots_cache[origin]

        for crawler in crawlers:
            tokens = crawler["user_agent_tokens"]
            ua = crawler.get("full_user_agent") or tokens[0]
            robots_only = bool(crawler.get("robots_only", False))

            # If default probe UA got 401/403 on robots.txt (possible WAF block
            # on unknown UA), retry robots.txt once with this crawler's own UA.
            rstate, rstatus, groups = base_rstate, base_rstatus, base_groups
            if base_rstate == "refused" and base_rstatus in (401, 403):
                cache_key = (origin, ua)
                if cache_key not in robots_ua_cache:
                    s2, b2 = fetcher(origin + "/robots.txt", ua, timeout)
                    robots_ua_cache[cache_key] = _classify_robots_response(s2, b2)
                rstate, rstatus, groups = robots_ua_cache[cache_key]

            if rstate == "ok":
                allowed = robots_allows(groups, tokens, path)
                robots_verdict = "allow" if allowed else "disallow"
            elif rstate == "refused":
                robots_verdict = "refused_treated_as_allow"  # RFC 9309
            else:
                robots_verdict = "unknown"

            if robots_only:
                results.append({
                    "url": url,
                    "crawler": crawler["name"],
                    "operator": crawler.get("operator"),
                    "purpose": crawler.get("purpose"),
                    "tier": crawler.get("tier"),
                    "robots_only": True,
                    "robots_status": rstate,
                    "robots_http_status": rstatus,
                    "robots_verdict": robots_verdict,
                    "http_status": None,
                    "http_skipped_reason": "robots_only_token",
                    "challenge": None,
                    "fetch_error": None,
                    "expected_found": {},
                    "pass": robots_verdict in ("allow", "refused_treated_as_allow"),
                })
                continue

            if delay > 0 and http_request_count > 0:
                time.sleep(delay)
            http_request_count += 1

            status, body = fetcher(url, ua, timeout)
            is_err = body.startswith("__error__:")
            text = "" if is_err else visible_text(body)
            title = "" if is_err else extract_title(body)
            is_challenge = (
                detect_challenge(status, body, body_text=text, title=title)
                if status is not None and not is_err
                else None
            )
            results.append({
                "url": url,
                "crawler": crawler["name"],
                "operator": crawler.get("operator"),
                "purpose": crawler.get("purpose"),
                "tier": crawler.get("tier"),
                "robots_only": False,
                "robots_status": rstate,
                "robots_http_status": rstatus,
                "robots_verdict": robots_verdict,
                "http_status": status,
                "challenge": is_challenge,
                "fetch_error": body[len("__error__:"):] if is_err else None,
                "expected_found": {s: (s in text) for s in expect},
                "pass": (
                    robots_verdict in ("allow", "refused_treated_as_allow")
                    and status == 200
                    and is_challenge is False
                    and all(s in text for s in expect)
                ),
            })
    return {
        "probe_note": (
            "UA probe pass != real crawler access; "
            "vendors may also verify by IP range / ASN / behaviour."
        ),
        "results": results,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="AI crawler UA x URL probe")
    ap.add_argument("urls", nargs="+", help="Target http/https URL(s)")
    ap.add_argument(
        "--expect",
        action="append",
        default=[],
        help="Key string that must appear in visible body text (repeatable)",
    )
    ap.add_argument(
        "--crawlers",
        default=None,
        help="Path to data/ai-crawlers.json (default: repository data/ai-crawlers.json)",
    )
    ap.add_argument(
        "--purpose",
        action="append",
        default=[],
        help="Filter crawlers by purpose (e.g. search, user-triggered, training)",
    )
    ap.add_argument(
        "--tier",
        action="append",
        type=int,
        default=[],
        help="Filter crawlers by tier (1, 2, or 3)",
    )
    ap.add_argument("--timeout", type=int, default=15, help="Per-request timeout (s)")
    ap.add_argument(
        "--delay",
        type=float,
        default=0.2,
        help="Delay in seconds between HTTP page requests (default: 0.2)",
    )
    args = ap.parse_args(argv)
    try:
        crawlers = load_crawlers(args.crawlers)
        crawlers = filter_crawlers(crawlers, purposes=args.purpose, tiers=args.tier)
        out = probe(
            args.urls,
            crawlers,
            expect=args.expect,
            timeout=args.timeout,
            delay=args.delay,
        )
    except net_safety.UnsafeURLError as exc:
        print(json.dumps({"error": str(exc)}, indent=2, ensure_ascii=False), file=sys.stderr)
        return 1
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, indent=2, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
