#!/usr/bin/env python3
# smoke_test.py — 零网络自测：全部断言只跑本地样例，不发任何请求。
# 运行：python3 tests/smoke_test.py（需要 requests + beautifulsoup4，
# 与 citability_scorer 的依赖一致）。全部通过时输出 PASS。
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "scripts"))

import ai_probe          # noqa: E402  (pure stdlib)
import snapshot          # noqa: E402  (pure stdlib + ai_probe)

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        FAILURES.append(name)
        print(f"FAIL  {name} {detail}")


# ---------------------------------------------------------- citability ----
print("[citability_scorer]")
import citability_scorer  # noqa: E402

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

# ------------------------------------------------------------- ai_probe ----
print("[ai_probe robots parsing]")
ROBOTS = """
# sample
User-agent: *
Disallow: /tmp/

User-agent: GPTBot
Disallow: /private/
Allow: /private/open.html

User-agent: CCBot
Disallow: /
"""
groups = ai_probe.parse_robots(ROBOTS)
check("3 groups parsed", len(groups) == 3, f"got {len(groups)}")
check("GPTBot blocked on /private/x",
      ai_probe.robots_allows(groups, "GPTBot", "/private/x") is False)
check("GPTBot allowed on /private/open.html (longer Allow wins)",
      ai_probe.robots_allows(groups, "GPTBot", "/private/open.html") is True)
check("GPTBot allowed on /public",
      ai_probe.robots_allows(groups, "GPTBot", "/public") is True)
check("CCBot blocked everywhere",
      ai_probe.robots_allows(groups, "CCBot", "/anything") is False)
check("unknown crawler falls back to * group (/tmp blocked)",
      ai_probe.robots_allows(groups, "PerplexityBot", "/tmp/a") is False)
check("unknown crawler allowed elsewhere",
      ai_probe.robots_allows(groups, "PerplexityBot", "/ok") is True)

print("[ai_probe probe() with fake fetcher]")
CRAWLERS = [
    {"name": "GPTBot", "operator": "OpenAI",
     "user_agent_tokens": ["GPTBot"], "full_user_agent": "GPTBot/1.2"},
    {"name": "CCBot", "operator": "Common Crawl",
     "user_agent_tokens": ["CCBot"], "full_user_agent": "CCBot/2.0"},
]
PAGE = ("<html><head><script>var secret='JS-ONLY';</script></head>"
        "<body><p>Price is $29 per month.</p></body></html>")


def fake_fetcher_factory(robots_status, robots_body):
    def fetch(url, ua, timeout):
        if url.endswith("/robots.txt"):
            return robots_status, robots_body
        return 200, PAGE
    return fetch


out = ai_probe.probe(["https://example.com/pricing"], CRAWLERS,
                     expect=["$29"],
                     fetcher=fake_fetcher_factory(200, ROBOTS))
by_name = {r["crawler"]: r for r in out["results"]}
check("GPTBot pass on allowed page with SSR price",
      by_name["GPTBot"]["pass"] is True)
check("script content stripped from visible text",
      by_name["GPTBot"]["expected_found"] == {"$29": True})
check("CCBot fail (robots disallow /)",
      by_name["CCBot"]["pass"] is False
      and by_name["CCBot"]["robots_verdict"] == "disallow")

out2 = ai_probe.probe(["https://example.com/pricing"], CRAWLERS,
                      expect=["$29"],
                      fetcher=fake_fetcher_factory(403, "Forbidden"))
check("robots 403 -> refused_treated_as_allow (RFC 9309)",
      all(r["robots_verdict"] == "refused_treated_as_allow"
          for r in out2["results"]))
check("refused robots does not fail the probe",
      all(r["pass"] is True for r in out2["results"]))

# ------------------------------------------------------------- snapshot ----
print("[snapshot diff]")
old = {"created_at": "2026-11-01T00:00:00+08:00", "url": "https://x/",
       "probe": {"results": [{"url": "https://x/", "crawler": "GPTBot",
                              "pass": False}]},
       "citability": {"average_all": 40.0, "average_top5": 55.0,
                      "optimal_length_passages": 0,
                      "total_blocks_analyzed": 6}}
new = {"created_at": "2026-12-01T00:00:00+08:00", "url": "https://x/",
       "probe": {"results": [{"url": "https://x/", "crawler": "GPTBot",
                              "pass": True}]},
       "citability": {"average_all": 52.5, "average_top5": 61.0,
                      "optimal_length_passages": 2,
                      "total_blocks_analyzed": 6}}
delta = snapshot.diff_snapshots(old, new)
check("probe change detected",
      delta["probe_changes"] == [{"url": "https://x/", "crawler": "GPTBot",
                                  "from": False, "to": True}],
      json.dumps(delta["probe_changes"]))
check("citability delta computed",
      delta["citability_changes"]["average_all"]["delta"] == 12.5)

# ---------------------------------------------------------------- done ----
if FAILURES:
    print(f"\nFAIL ({len(FAILURES)}): {', '.join(FAILURES)}")
    sys.exit(1)
print("\nPASS")
