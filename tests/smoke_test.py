#!/usr/bin/env python3
# smoke_test.py — 零网络自测：全部断言只跑本地样例，不发任何网络请求。
# 运行：pip install -r requirements.txt && python3 tests/smoke_test.py
# 全部通过时输出 PASS 并返回退出码 0。
import json
import os
import sys
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO_ROOT, "scripts"))

import ai_probe            # noqa: E402  (pure stdlib)
import citability_scorer   # noqa: E402  (bs4 + stdlib)
import fetch_page          # noqa: E402  (requests + bs4)
import llmstxt_generator   # noqa: E402  (requests + bs4)
import net_safety          # noqa: E402  (pure stdlib)
import snapshot            # noqa: E402  (pure stdlib + ai_probe)

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        FAILURES.append(name)
        print(f"FAIL  {name} {detail}")


def check_raises(name, exc_type, fn):
    try:
        fn()
    except exc_type:
        print(f"  ok  {name}")
        return
    except Exception as exc:
        FAILURES.append(name)
        print(f"FAIL  {name} (raised {type(exc).__name__}: {exc}, expected {exc_type.__name__})")
        return
    FAILURES.append(name)
    print(f"FAIL  {name} (did not raise {exc_type.__name__})")


# --------------------------------------------------- data/ai-crawlers.json ----
print("[data/ai-crawlers.json]")
crawlers_file = os.path.join(REPO_ROOT, "data", "ai-crawlers.json")
with open(crawlers_file, "rb") as f:
    raw_bytes = f.read()
check("ai-crawlers.json ends with trailing newline", raw_bytes.endswith(b"\n"))
crawlers_doc = json.loads(raw_bytes.decode("utf-8"))
crawlers_list = crawlers_doc["crawlers"]
by_crawler = {c["name"]: c for c in crawlers_list}

required_fields = {
    "name", "operator", "purpose", "tier", "robots_only",
    "user_agent_tokens", "doc_url", "verification_status", "verified_at", "summary",
}
check(
    "all crawlers contain required metadata fields",
    all(required_fields.issubset(c.keys()) for c in crawlers_list),
)
check("GPTBot purpose is training (not search-and-training)",
      by_crawler["GPTBot"]["purpose"] == "training")
check("OAI-SearchBot purpose is search",
      by_crawler["OAI-SearchBot"]["purpose"] == "search")
check("ClaudeBot purpose is training (not search)",
      by_crawler["ClaudeBot"]["purpose"] == "training")
check("Claude-SearchBot present as search crawler",
      "Claude-SearchBot" in by_crawler and by_crawler["Claude-SearchBot"]["purpose"] == "search")
check("Claude-User present as user-triggered crawler",
      "Claude-User" in by_crawler and by_crawler["Claude-User"]["purpose"] == "user-triggered")
check("Perplexity-User present as user-triggered crawler",
      "Perplexity-User" in by_crawler and by_crawler["Perplexity-User"]["purpose"] == "user-triggered")
check("Googlebot present as search crawler",
      "Googlebot" in by_crawler and by_crawler["Googlebot"]["purpose"] == "search")
check("Meta-ExternalAgent / Meta-ExternalFetcher / Meta-WebIndexer present",
      all(k in by_crawler for k in ("Meta-ExternalAgent", "Meta-ExternalFetcher", "Meta-WebIndexer")))
check("Google-Extended and Applebot-Extended marked robots_only=True",
      by_crawler["Google-Extended"]["robots_only"] is True
      and by_crawler["Applebot-Extended"]["robots_only"] is True
      and by_crawler["Google-Extended"]["full_user_agent"] is None
      and by_crawler["Applebot-Extended"]["full_user_agent"] is None)
check("unverifiable/legacy tokens explicitly marked UNVERIFIED",
      all(by_crawler[k]["verification_status"] == "UNVERIFIED"
          for k in ("Bytespider", "anthropic-ai", "FacebookBot", "cohere-ai")))

# ------------------------------------------------------- net_safety / SSRF ----
print("[net_safety SSRF & scheme guard]")
for bad_url in (
    "file:///etc/passwd",
    "ftp://example.com/resource",
    "javascript:alert(1)",
    "",
    "http://127.0.0.1/",
    "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.1/",
    "http://172.16.0.1/",
    "http://192.168.1.1/",
    "http://100.64.0.1/",
    "http://0.0.0.0/",
    "http://[::1]/",
    "http://[::ffff:127.0.0.1]/",
    "http://[::ffff:169.254.169.254]/",
    "http://localhost/",
    "http://metadata.google.internal/",
):
    check_raises(
        f"blocks {bad_url or '<empty>'}",
        net_safety.UnsafeURLError,
        lambda u=bad_url: net_safety.validate_url(u, resolver=lambda h, p: ["93.184.216.34"]),
    )

check(
    "allows public http/https URL resolving to public IP",
    net_safety.validate_url(
        "https://example.com/pricing",
        resolver=lambda h, p: ["93.184.216.34"],
    ).netloc == "example.com",
)
check_raises(
    "blocks DNS resolving to private IP",
    net_safety.UnsafeURLError,
    lambda: net_safety.validate_url(
        "https://rebind.example.com/",
        resolver=lambda h, p: ["127.0.0.1"],
    ),
)


class _FakeResp:
    def __init__(self, status_code, text="", headers=None, url=""):
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}
        self.url = url

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _FakeRequester:
    def __init__(self, responses):
        self._responses = responses

    def get(self, url, **kwargs):
        return self._responses[url]


redirect_to_imds = _FakeRequester({
    "https://example.com/start": _FakeResp(
        302, headers={"Location": "http://169.254.169.254/latest/meta-data/"}
    ),
})
check_raises(
    "blocks 302 redirect to link-local IMDS IP",
    net_safety.UnsafeURLError,
    lambda: net_safety.safe_requests_get(
        "https://example.com/start",
        requester=redirect_to_imds,
        resolver=lambda h, p: ["93.184.216.34"],
    ),
)

cross_origin_redirect = _FakeRequester({
    "https://example.com/a": _FakeResp(
        302, headers={"Location": "https://other.example.org/b"}
    ),
})
check_raises(
    "blocks cross-origin redirect when same_origin_only=True",
    net_safety.UnsafeURLError,
    lambda: net_safety.safe_requests_get(
        "https://example.com/a",
        same_origin_only=True,
        requester=cross_origin_redirect,
        resolver=lambda h, p: ["93.184.216.34"],
    ),
)

file_status, file_body = ai_probe._fetch(
    "file://" + os.path.join(REPO_ROOT, "LICENSE"), "GPTBot/1.4", 5
)
check("ai_probe._fetch blocks file:// local file read",
      file_status is None and file_body.startswith("__error__:"),
      f"got status={file_status} body={file_body[:40]!r}")

# ---------------------------------------------------------- citability ----
print("[citability_scorer]")
STRONG = (
    "AnswerIndex is a measurement project that tracks how the top 10,000 "
    "websites treat AI crawlers. In the November 25, 2026 census, 1,067 of "
    "the 6,368 determinable sites blocked GPTBot — 16.8 percent, ranking "
    "third among the 14 agents measured. The other 5,301 sites (83.2 "
    "percent) allowed it. Verdicts follow RFC 9309 group selection: a site "
    "counts as blocking only when a matching group explicitly disallows "
    "that agent. Sites whose robots.txt refused the request with HTTP 401 "
    "or 403 are excluded from the denominator rather than counted as "
    "blocking, because the specification treats a 4xx response as an "
    "unavailable file with no restrictions. Blocking GPTBot prevents "
    "OpenAI from using a site for model training, and it does not affect "
    "ChatGPT search visibility, which is governed by a separate crawler "
    "named OAI-SearchBot that only 6.7 percent of sites blocked. The full "
    "per-site dataset is published for free download with attribution, and "
    "the census repeats monthly so changes can be tracked over time."
)
WEAK = ("It is good and it is nice and it has things and stuff and it works "
        "well for people who like it and use it every day at home or work "
        "or anywhere else they want to use it really.")
blocks_html = ["<h2>How many websites block GPTBot?</h2><p>" + STRONG + "</p>"]
for i in range(5):
    blocks_html.append(f"<h2>Section {i}</h2><p>" + WEAK + "</p>")
sample_html = "<html><body>" + "".join(blocks_html) + "</body></html>"

result = citability_scorer.analyze_html(sample_html, url="local://sample")
check("output has average_all", "average_all" in result)
check("output has average_top5", "average_top5" in result)
check("all 6 blocks analyzed", result["total_blocks_analyzed"] == 6,
      f"got {result['total_blocks_analyzed']}")
check("average_top5 >= average_all",
      result["average_top5"] >= result["average_all"],
      f"top5={result['average_top5']} all={result['average_all']}")
check("average_top5 strictly above average_all (weak blocks drag the mean)",
      result["average_top5"] > result["average_all"],
      f"top5={result['average_top5']} all={result['average_all']}")
check("one optimal-length passage (134-167 words)",
      result["optimal_length_passages"] == 1,
      f"got {result['optimal_length_passages']}")
check("legacy field kept as alias of average_all",
      result["average_citability_score"] == result["average_all"])

inline_html = (
    "<html><body><h2>Pricing?</h2>"
    "<p>The tool is <strong>$29</strong> per month and saves "
    "<a href='/x'>50%</a> of time for 1,000 users in 2027 across our "
    "benchmark study at rankedaitool.com with $29.99 plans.</p>"
    "</body></html>"
)
inline_res = citability_scorer.analyze_html(inline_html, reference_year=2026)
inline_block = inline_res["all_blocks"][0]
check("inline HTML tags do not glue words ($29 and 50% separated)",
      "is $29 per month and saves 50% of time" in inline_block["preview"],
      inline_block["preview"])
check("year 2027 recognized dynamically (no 2026 expiry)",
      citability_scorer.score_passage(
          "Benchmark published in 2027 covering global adoption.", reference_year=2026
      )["breakdown"]["statistical_density"] == 2
      and citability_scorer.score_passage(
          "Benchmark published in 2027 covering global adoption.", reference_year=2027
      )["breakdown"]["statistical_density"] == 2)
check("decimals and domains do not split sentences",
      len(citability_scorer._split_sentences(
          "Visit rankedaitool.com for 16.8% savings on $29.99 plans. Updated in 2027."
      )) == 2)

nested_html = (
    "<html><body><h2>List</h2><ul>"
    "<li><p>Alpha beta gamma delta epsilon zeta eta theta iota kappa.</p></li>"
    "<li><p>Lambda mu nu xi omicron pi rho sigma tau upsilon.</p></li>"
    "</ul></body></html>"
)
nested_res = citability_scorer.analyze_html(nested_html)
check("nested <ul><li><p> is not double-counted (20 words, not 40)",
      nested_res["all_blocks"][0]["word_count"] == 20,
      f"got {nested_res['all_blocks'][0]['word_count']}")

multi_p_html = (
    "<html><body><h2>Multi</h2>"
    "<p>First paragraph has enough words to be collected cleanly here today.</p>"
    "<p>Second paragraph adds structure and more than five words as well.</p>"
    "</body></html>"
)
single_p_html = (
    "<html><body><h2>Single</h2>"
    "<p>First paragraph has enough words to be collected cleanly here today "
    "Second paragraph adds structure and more than five words as well.</p>"
    "</body></html>"
)
multi_sr = citability_scorer.analyze_html(multi_p_html)["all_blocks"][0]["breakdown"]["structural_readability"]
single_sr = citability_scorer.analyze_html(single_p_html)["all_blocks"][0]["breakdown"]["structural_readability"]
check("multi-paragraph HTML preserves newline structural_readability bonus",
      multi_sr > single_sr, f"multi={multi_sr} single={single_sr}")

# ------------------------------------------------------------- ai_probe ----
print("[ai_probe robots, challenge, title, query string, robots_only]")
ROBOTS = """
# sample
User-agent: *
Disallow: /tmp/

User-agent: GPTBot
Disallow: /private/
Allow: /private/open.html

User-agent: CCBot
Disallow: /

User-agent: Google
Disallow: /google-only/

User-agent: PerplexityBot
Disallow: /*?sort=
"""
groups = ai_probe.parse_robots(ROBOTS)
check("5 groups parsed", len(groups) == 5, f"got {len(groups)}")
check("GPTBot blocked on /private/x",
      ai_probe.robots_allows(groups, "GPTBot", "/private/x") is False)
check("GPTBot allowed on /private/open.html (longer Allow wins)",
      ai_probe.robots_allows(groups, "GPTBot", "/private/open.html") is True)
check("GPTBot allowed on /public",
      ai_probe.robots_allows(groups, "GPTBot", "/public") is True)
check("CCBot blocked everywhere",
      ai_probe.robots_allows(groups, "CCBot", "/anything") is False)
check("unknown crawler falls back to * group (/tmp blocked)",
      ai_probe.robots_allows(groups, "OAI-SearchBot", "/tmp/a") is False)
check("unknown crawler allowed elsewhere",
      ai_probe.robots_allows(groups, "OAI-SearchBot", "/ok") is True)
check("short prefix 'Google' does not leak into Google-Extended / GoogleOther",
      ai_probe.robots_allows(groups, "Google-Extended", "/google-only/a") is True
      and ai_probe.robots_allows(groups, "GoogleOther", "/google-only/a") is True)
check("query string matched in robots.txt (Disallow: /*?sort=)",
      ai_probe.robots_allows(groups, "PerplexityBot", "/list?sort=price") is False
      and ai_probe.robots_allows(groups, "PerplexityBot", "/list") is True)

print("[ai_probe probe() with fake fetcher]")
CRAWLERS = [
    {"name": "GPTBot", "operator": "OpenAI", "purpose": "training", "tier": 1,
     "robots_only": False, "user_agent_tokens": ["GPTBot"], "full_user_agent": "GPTBot/1.4"},
    {"name": "PerplexityBot", "operator": "Perplexity", "purpose": "search", "tier": 1,
     "robots_only": False, "user_agent_tokens": ["PerplexityBot"], "full_user_agent": "PerplexityBot/1.0"},
    {"name": "CCBot", "operator": "Common Crawl", "purpose": "training", "tier": 3,
     "robots_only": False, "user_agent_tokens": ["CCBot"], "full_user_agent": "CCBot/2.0"},
    {"name": "Google-Extended", "operator": "Google", "purpose": "training", "tier": 2,
     "robots_only": True, "user_agent_tokens": ["Google-Extended"], "full_user_agent": None},
]
PAGE = ("<html><head><title>Pricing $999</title><script>var secret='JS-ONLY';</script></head>"
        "<body><p>Price is $29 per month. Free tier requires solving a CAPTCHA.</p></body></html>")

page_fetch_uas = []


def fake_fetcher_factory(robots_status, robots_body, page_body=PAGE):
    def fetch(url, ua, timeout):
        if url.endswith("/robots.txt"):
            return robots_status, robots_body
        page_fetch_uas.append(ua)
        return 200, page_body
    return fetch


out = ai_probe.probe(["https://example.com/pricing"], CRAWLERS,
                     expect=["$29"],
                     fetcher=fake_fetcher_factory(200, ROBOTS))
by_name = {r["crawler"]: r for r in out["results"]}
check("GPTBot pass on allowed page with SSR price mentioning CAPTCHA",
      by_name["GPTBot"]["pass"] is True and by_name["GPTBot"]["challenge"] is False)
check("script content stripped from visible text",
      by_name["GPTBot"]["expected_found"] == {"$29": True})
check("<title> text ($999) does NOT leak into visible_text",
      "$999" not in ai_probe.visible_text(PAGE))
check("CCBot fail (robots disallow /)",
      by_name["CCBot"]["pass"] is False
      and by_name["CCBot"]["robots_verdict"] == "disallow")
check("robots_only token skips HTTP page request",
      by_name["Google-Extended"]["http_status"] is None
      and by_name["Google-Extended"]["http_skipped_reason"] == "robots_only_token"
      and "Google-Extended" not in page_fetch_uas)
check("probe results carry purpose/tier/robots_only metadata",
      by_name["PerplexityBot"]["purpose"] == "search"
      and by_name["PerplexityBot"]["tier"] == 1
      and by_name["PerplexityBot"]["robots_only"] is False)

# Challenge HTML signature detection (cf-chl inside <script>)
CF_PAGE = (
    "<html><head><script src='/cdn-cgi/challenge-platform/h/b/cf-chl.js'></script></head>"
    "<body><p>Price is $29</p></body></html>"
)
out_cf = ai_probe.probe(["https://example.com/pricing"], CRAWLERS[:1],
                        expect=["$29"],
                        fetcher=fake_fetcher_factory(200, ROBOTS, page_body=CF_PAGE))
check("HTML challenge script (cf-chl / challenge-platform) detected as challenge",
      out_cf["results"][0]["challenge"] is True and out_cf["results"][0]["pass"] is False)

# Query string honored in probe()
out_q = ai_probe.probe(["https://example.com/list?sort=price"], [CRAWLERS[1]],
                       expect=["$29"],
                       fetcher=fake_fetcher_factory(200, ROBOTS))
check("probe() honors query string in robots.txt evaluation",
      out_q["results"][0]["robots_verdict"] == "disallow"
      and out_q["results"][0]["pass"] is False)

# RFC 9309 robots 403 -> refused_treated_as_allow
out2 = ai_probe.probe(["https://example.com/pricing"], CRAWLERS[:2],
                      expect=["$29"],
                      fetcher=fake_fetcher_factory(403, "Forbidden"))
check("robots 403 -> refused_treated_as_allow (RFC 9309)",
      all(r["robots_verdict"] == "refused_treated_as_allow"
          for r in out2["results"]))
check("refused robots does not fail the probe",
      all(r["pass"] is True for r in out2["results"]))

# WAF blocking probe UA on robots.txt but serving 200 to real crawler UA
def waf_robots_fetcher(url, ua, timeout):
    if url.endswith("/robots.txt"):
        if ua == "local-seo-geo-probe/1.0":
            return 403, "WAF blocked probe UA"
        return 200, "User-agent: GPTBot\nDisallow: /\n"
    return 200, PAGE


out_waf = ai_probe.probe(["https://example.com/pricing"], [CRAWLERS[0]],
                         expect=["$29"], fetcher=waf_robots_fetcher)
check("WAF 403 on probe UA falls back to crawler UA for robots.txt",
      out_waf["results"][0]["robots_verdict"] == "disallow")

check("filter_crawlers filters by purpose and tier",
      len(ai_probe.filter_crawlers(CRAWLERS, purposes=["search"], tiers=[1])) == 1)

# ------------------------------------------------------- fetch_page parity ----
print("[fetch_page robots SSOT parity, blocks & sitemap XML]")
PARITY_ROBOTS = """
User-agent: GPTBot
User-agent: ClaudeBot
Disallow: /

User-agent: perplexitybot
Disallow: /

User-agent: OAI-SearchBot
Disallow: /
Allow: /
"""
fp_robots = fetch_page.analyze_robots_content(PARITY_ROBOTS, path="/")
fp_status = fp_robots["ai_crawler_status"]
check("fetch_page robots uses data/ai-crawlers.json & matches ai_probe (GPTBot/ClaudeBot/PerplexityBot/OAI-SearchBot)",
      fp_status["GPTBot"] == "DISALLOW"
      and fp_status["ClaudeBot"] == "DISALLOW"
      and fp_status["PerplexityBot"] == "DISALLOW"
      and fp_status["OAI-SearchBot"] == "ALLOW",
      json.dumps({k: fp_status.get(k) for k in ("GPTBot", "ClaudeBot", "PerplexityBot", "OAI-SearchBot")}))

fp_blocks = fetch_page.extract_content_blocks(
    "<html><body>"
    "<h2>First</h2><p>Alpha <strong>$10</strong> beta.</p>"
    "<h2>Second</h2><ul><li><p>One two three.</p></li></ul>"
    "</body></html>"
)
check("fetch_page extract_content_blocks separates inline tags & tracks per-block tag_types",
      len(fp_blocks) == 2
      and fp_blocks[0]["content"] == "Alpha $10 beta."
      and fp_blocks[0]["tag_types"] == ["p"]
      and fp_blocks[1]["word_count"] == 3
      and fp_blocks[1]["tag_types"] == ["ul"],
      json.dumps(fp_blocks))

SITEMAP_XML = """<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/a</loc></url>
  <url><loc>https://example.com/b</loc></url>
</urlset>"""
child_sms, direct_urls = fetch_page._parse_sitemap_xml(SITEMAP_XML)
check("sitemap XML parsed cleanly via stdlib ElementTree",
      child_sms == [] and direct_urls == ["https://example.com/a", "https://example.com/b"])

# ------------------------------------------------------ llmstxt_generator ----
print("[llmstxt_generator]")
SAMPLE_LLMS = """# Example
> Official docs
## Guides
- [Pricing](https://example.com/pricing): Plans
* [FAQ](https://example.com/faq): Common questions
"""
llms_val = llmstxt_generator.validate_llmstxt_content(SAMPLE_LLMS)
check("validate_llmstxt_content accepts both '-' and '*' links",
      llms_val["format_valid"] is True and llms_val["link_count"] == 2,
      json.dumps({k: llms_val[k] for k in ("format_valid", "link_count", "issues")}))

with mock.patch.object(
    net_safety,
    "safe_requests_get",
    return_value=(_FakeResp(500, "<html><title>500 Error</title></html>"), []),
):
    gen_500 = llmstxt_generator.generate_llmstxt("https://example.com/")
check("generate_llmstxt rejects HTTP 500 without generating broken file",
      "error" in gen_500 and gen_500["generated_llmstxt"] == "")

NO_EMAIL_HOME = (
    "<html><head><title>Acme</title><meta name='description' content='Acme tools'></head>"
    "<body><a href='/pricing'>Pricing</a></body></html>"
)
with mock.patch.object(
    net_safety,
    "safe_requests_get",
    return_value=(_FakeResp(200, NO_EMAIL_HOME, url="https://example.com/"), []),
):
    gen_ok = llmstxt_generator.generate_llmstxt("https://example.com/")
check("generate_llmstxt does NOT fabricate contact@ email when absent",
      "contact@example.com" not in gen_ok["generated_llmstxt"]
      and "contact@example.com" not in gen_ok["generated_llmstxt_full"])

EMAIL_HOME = (
    "<html><head><title>Acme</title></head>"
    "<body><a href='mailto:hello@example.com'>Email us</a></body></html>"
)
with mock.patch.object(
    net_safety,
    "safe_requests_get",
    return_value=(_FakeResp(200, EMAIL_HOME, url="https://example.com/"), []),
):
    gen_em = llmstxt_generator.generate_llmstxt("https://example.com/")
check("generate_llmstxt includes real mailto: email when present on page",
      "- Email: hello@example.com" in gen_em["generated_llmstxt"])

# ------------------------------------------------------------- snapshot ----
print("[snapshot filename & diff]")
fn1 = snapshot.snapshot_filename("https://example.com/pricing", "2026-12-23")
fn2 = snapshot.snapshot_filename("https://example.com/best/ai-video", "2026-12-23")
fn3 = snapshot.snapshot_filename("https://example.com/list?a=1", "2026-12-23")
fn4 = snapshot.snapshot_filename("https://example.com/list?a=2", "2026-12-23")
check("same-host multi-page same-day snapshots produce distinct filenames",
      fn1 != fn2 and "pricing" in fn1 and "best-ai-video" in fn2,
      f"fn1={fn1} fn2={fn2}")
check("different query strings produce distinct snapshot filenames",
      fn3 != fn4, f"fn3={fn3} fn4={fn4}")

old = {
    "created_at": "2026-11-01T00:00:00+08:00",
    "url": "https://x/",
    "probe": {"results": [
        {"url": "https://x/", "crawler": "GPTBot", "pass": False,
         "robots_verdict": "disallow", "http_status": 200, "challenge": False},
        {"url": "https://x/", "crawler": "CCBot", "pass": False,
         "robots_verdict": "disallow", "http_status": 200, "challenge": False},
    ]},
    "citability": {"average_all": 40.0, "average_top5": 55.0,
                   "optimal_length_passages": 0, "total_blocks_analyzed": 6},
    "llms_txt": {"exists": False, "format_valid": False, "section_count": 0, "link_count": 0},
}
new = {
    "created_at": "2026-12-01T00:00:00+08:00",
    "url": "https://x/",
    "probe": {"results": [
        {"url": "https://x/", "crawler": "GPTBot", "pass": True,
         "robots_verdict": "allow", "http_status": 200, "challenge": False},
        {"url": "https://x/", "crawler": "CCBot", "pass": False,
         "robots_verdict": "allow", "http_status": 503, "challenge": True},
    ]},
    "citability": {"average_all": 52.5, "average_top5": 61.0,
                   "optimal_length_passages": 2, "total_blocks_analyzed": 6},
    "llms_txt": {"exists": True, "format_valid": True, "section_count": 3, "link_count": 12},
}
delta = snapshot.diff_snapshots(old, new)
check("probe change detected",
      delta["probe_changes"] == [{"url": "https://x/", "crawler": "GPTBot",
                                  "from": False, "to": True}],
      json.dumps(delta["probe_changes"]))
check("probe failure-reason change detected even when pass stays False",
      len(delta.get("probe_detail_changes", [])) == 1
      and delta["probe_detail_changes"][0]["crawler"] == "CCBot"
      and delta["probe_detail_changes"][0]["changes"]["http_status"] == {"from": 200, "to": 503},
      json.dumps(delta.get("probe_detail_changes")))
check("citability delta computed",
      delta["citability_changes"]["average_all"]["delta"] == 12.5)
check("llms_txt delta computed",
      delta["llms_txt_changes"]["exists"] == {"from": False, "to": True}
      and delta["llms_txt_changes"]["format_valid"] == {"from": False, "to": True})
check_raises(
    "diff_snapshots refuses to diff snapshots of different URLs",
    ValueError,
    lambda: snapshot.diff_snapshots(old, {**new, "url": "https://y/"}),
)

# ---------------------------------------------------------------- done ----
if FAILURES:
    print(f"\nFAIL ({len(FAILURES)}): {', '.join(FAILURES)}")
    sys.exit(1)
print("\nPASS")
