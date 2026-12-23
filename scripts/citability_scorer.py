#!/usr/bin/env python3
# Copyright (c) 2026 Zubair Trabzada (MIT License)
# 来源：改编自 geo-seo-claude @ 989cae01e8ebbc42a9ec798eb9e7cb423f5ec89c 的 scripts/citability_scorer.py。
# 归属与完整 MIT 许可证见本技能包 NOTICE.md。
# 本地补丁：
# - 2026-11-29：页级输出同时给出 average_all（全部块平均）与 average_top5（前 5 块平均），
#   average_citability_score 保留为 average_all 的兼容别名；新增 analyze_html() 供离线测试。
# - 2026-12-23：改用标准库 html.parser（去除 lxml 依赖）；requests 改为联网时按需导入并接入
#   net_safety 防 SSRF / file://；修复行内标签词粘连、嵌套标签双倍计数、年份正则动态按当前年计算、
#   保留段落换行符使结构分生效、修复小数点/域名句切分、补齐 argparse CLI 与非零错误退出码。
# 注意：134-167 词最优区间与各项权重是上游启发式、无公开出处 [UNVERIFIED]，
# 只用于同一站点页面间的相对比较，不作对外结论或 Google 官方标准。
# ---
"""
Citability Scorer — Analyzes content blocks for AI citation readiness.
Scores passages based on heuristic patterns (134-167 words [UNVERIFIED],
self-containment, structural readability, statistical density, uniqueness).

Usage (from repository root):
  python3 scripts/citability_scorer.py <url> [--timeout 30]
"""

import argparse
import datetime
import json
import os
import re
import sys
from typing import Optional

try:
    from bs4 import BeautifulSoup
except ImportError:
    print(
        "ERROR: Required packages not installed. Run: pip install -r requirements.txt",
        file=sys.stderr,
    )
    sys.exit(1)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import net_safety  # noqa: E402


def _clean_element_text(element) -> str:
    """Extract text with whitespace separator so inline tags never glue words."""
    raw = element.get_text(separator=" ", strip=True)
    text = re.sub(r"\s+", " ", raw)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    return text.strip()


def _split_sentences(text: str) -> list:
    """Split text into non-empty sentences without breaking decimals or domains."""
    return [
        s.strip()
        for s in re.split(r"[.!?]+(?=\s|$)|\n+", text)
        if s.strip()
    ]


def score_passage(
    text: str,
    heading: Optional[str] = None,
    *,
    reference_year: Optional[int] = None,
) -> dict:
    """Score a single passage for AI citability (0-100)."""
    words = text.split()
    word_count = len(words)

    scores = {
        "answer_block_quality": 0,
        "self_containment": 0,
        "structural_readability": 0,
        "statistical_density": 0,
        "uniqueness_signals": 0,
    }

    # === 1. Answer Block Quality (30%) ===
    abq_score = 0

    definition_patterns = [
        r"\b\w+\s+is\s+(?:a|an|the)\s",
        r"\b\w+\s+refers?\s+to\s",
        r"\b\w+\s+means?\s",
        r"\b\w+\s+(?:can be |are )?defined\s+as\s",
        r"\bin\s+(?:simple|other)\s+(?:terms|words)\s*,",
    ]
    for pattern in definition_patterns:
        if re.search(pattern, text, re.IGNORECASE):
            abq_score += 15
            break

    first_60_words = " ".join(words[:60])
    if any(
        re.search(p, first_60_words, re.IGNORECASE)
        for p in [
            r"\b(?:is|are|was|were|means?|refers?)\b",
            r"\d+%",
            r"\$[\d,]+",
            r"\d+\s+(?:million|billion|thousand)",
        ]
    ):
        abq_score += 15

    if heading and heading.endswith("?"):
        abq_score += 10

    sentences = _split_sentences(text)
    short_clear_sentences = sum(
        1 for s in sentences if 5 <= len(s.split()) <= 25
    )
    if sentences:
        clarity_ratio = short_clear_sentences / len(sentences)
        abq_score += int(clarity_ratio * 10)

    if re.search(
        r"(?:according to|research shows|studies? (?:show|indicate|suggest|found)|data (?:shows|indicates|suggests))",
        text,
        re.IGNORECASE,
    ):
        abq_score += 10

    scores["answer_block_quality"] = min(abq_score, 30)

    # === 2. Self-Containment (25%) ===
    sc_score = 0

    if 134 <= word_count <= 167:
        sc_score += 10
    elif 100 <= word_count <= 200:
        sc_score += 7
    elif 80 <= word_count <= 250:
        sc_score += 4
    elif word_count < 30 or word_count > 400:
        sc_score += 0
    else:
        sc_score += 2

    pronoun_count = len(
        re.findall(
            r"\b(?:it|they|them|their|this|that|these|those|he|she|his|her)\b",
            text,
            re.IGNORECASE,
        )
    )
    if word_count > 0:
        pronoun_ratio = pronoun_count / word_count
        if pronoun_ratio < 0.02:
            sc_score += 8
        elif pronoun_ratio < 0.04:
            sc_score += 5
        elif pronoun_ratio < 0.06:
            sc_score += 3

    proper_nouns = len(re.findall(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\b", text))
    if proper_nouns >= 3:
        sc_score += 7
    elif proper_nouns >= 1:
        sc_score += 4

    scores["self_containment"] = min(sc_score, 25)

    # === 3. Structural Readability (20%) ===
    sr_score = 0

    if sentences:
        avg_sentence_length = word_count / len(sentences)
        if 10 <= avg_sentence_length <= 20:
            sr_score += 8
        elif 8 <= avg_sentence_length <= 25:
            sr_score += 5
        else:
            sr_score += 2

    if re.search(
        r"(?:first|second|third|finally|additionally|moreover|furthermore)",
        text,
        re.IGNORECASE,
    ):
        sr_score += 4

    if re.search(r"(?:\d+[\.\)]\s|\b(?:step|tip|point)\s+\d+)", text, re.IGNORECASE):
        sr_score += 4

    if "\n" in text:
        sr_score += 4

    scores["structural_readability"] = min(sr_score, 20)

    # === 4. Statistical Density (15%) ===
    sd_score = 0

    pct_count = len(re.findall(r"\d+(?:\.\d+)?%", text))
    sd_score += min(pct_count * 3, 6)

    dollar_count = len(
        re.findall(r"\$[\d,]+(?:\.\d+)?(?:\s*(?:million|billion|M|B|K))?", text)
    )
    sd_score += min(dollar_count * 3, 5)

    number_count = len(
        re.findall(
            r"\b\d+(?:,\d{3})*(?:\.\d+)?\s+(?:users|customers|pages|sites|companies|businesses|people|percent|times|x\b)",
            text,
            re.IGNORECASE,
        )
    )
    sd_score += min(number_count * 2, 4)

    # Dynamic recency window: [current_year - 3, current_year + 1]
    base_year = reference_year if reference_year is not None else datetime.date.today().year
    recent_years = {str(y) for y in range(base_year - 3, base_year + 2)}
    year_count = sum(1 for y in re.findall(r"\b20\d{2}\b", text) if y in recent_years)
    if year_count > 0:
        sd_score += 2

    source_patterns = [
        r"(?:according to|per|from|by)\s+[A-Z]",
        r"(?:Gartner|Forrester|McKinsey|Harvard|Stanford|MIT|Google|Microsoft|OpenAI|Anthropic)",
        r"\([A-Z][a-z]+(?:\s+\d{4})?\)",
    ]
    for pattern in source_patterns:
        if re.search(pattern, text):
            sd_score += 2

    scores["statistical_density"] = min(sd_score, 15)

    # === 5. Uniqueness Signals (10%) ===
    us_score = 0

    if re.search(
        r"(?:our (?:research|study|data|analysis|survey|findings)|we (?:found|discovered|analyzed|surveyed|measured))",
        text,
        re.IGNORECASE,
    ):
        us_score += 5

    if re.search(
        r"(?:case study|for example|for instance|in practice|real-world|hands-on)",
        text,
        re.IGNORECASE,
    ):
        us_score += 3

    if re.search(r"(?:using|with|via|through)\s+[A-Z][a-z]+", text):
        us_score += 2

    scores["uniqueness_signals"] = min(us_score, 10)

    total = sum(scores.values())

    if total >= 80:
        grade = "A"
        label = "Highly Citable"
    elif total >= 65:
        grade = "B"
        label = "Good Citability"
    elif total >= 50:
        grade = "C"
        label = "Moderate Citability"
    elif total >= 35:
        grade = "D"
        label = "Low Citability"
    else:
        grade = "F"
        label = "Poor Citability"

    return {
        "heading": heading,
        "word_count": word_count,
        "total_score": total,
        "grade": grade,
        "label": label,
        "breakdown": scores,
        "preview": " ".join(words[:30]) + ("..." if word_count > 30 else ""),
    }


def analyze_page_citability(url: str, timeout: int = 30) -> dict:
    """Analyze all content blocks on a remote page for citability."""
    try:
        response, _ = net_safety.safe_requests_get(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
            },
            timeout=timeout,
        )
        response.raise_for_status()
    except ImportError:
        return {
            "error": "Required package 'requests' not installed. Run: pip install -r requirements.txt"
        }
    except Exception as e:
        return {"error": f"Failed to fetch page: {str(e)}"}

    soup = BeautifulSoup(response.text, "html.parser")
    return _score_soup(soup, url)


def analyze_html(html: str, url: str = "local://sample", *, reference_year: Optional[int] = None) -> dict:
    """Offline variant: score a local HTML string without any network access."""
    soup = BeautifulSoup(html, "html.parser")
    return _score_soup(soup, url, reference_year=reference_year)


def _score_soup(soup, url: str, *, reference_year: Optional[int] = None) -> dict:
    """Score all content blocks of an already-parsed page."""
    for element in soup.find_all(
        ["script", "style", "nav", "footer", "header", "aside", "form"]
    ):
        element.decompose()

    blocks = []
    current_heading = "Introduction"
    current_paragraphs = []

    for element in soup.find_all(["h1", "h2", "h3", "h4", "p", "ul", "ol", "table"]):
        if element.name.startswith("h"):
            if current_paragraphs:
                combined = "\n".join(current_paragraphs)
                if len(combined.split()) >= 20:
                    blocks.append(
                        {"heading": current_heading, "content": combined}
                    )
            current_heading = _clean_element_text(element)
            current_paragraphs = []
        else:
            # Avoid double-counting <p>/<ul>/<ol>/<table> nested inside an already collected container
            if element.find_parent(["ul", "ol", "table", "p"]) is not None:
                continue
            text = _clean_element_text(element)
            if text and len(text.split()) >= 5:
                current_paragraphs.append(text)

    if current_paragraphs:
        combined = "\n".join(current_paragraphs)
        if len(combined.split()) >= 20:
            blocks.append({"heading": current_heading, "content": combined})

    scored_blocks = []
    for block in blocks:
        score = score_passage(
            block["content"], block["heading"], reference_year=reference_year
        )
        scored_blocks.append(score)

    if scored_blocks:
        avg_score = sum(b["total_score"] for b in scored_blocks) / len(scored_blocks)
        top_blocks = sorted(scored_blocks, key=lambda x: x["total_score"], reverse=True)[:5]
        avg_top5 = sum(b["total_score"] for b in top_blocks) / len(top_blocks)
        bottom_blocks = sorted(scored_blocks, key=lambda x: x["total_score"])[:5]
        optimal_count = sum(
            1 for b in scored_blocks if 134 <= b["word_count"] <= 167
        )
    else:
        avg_score = 0
        avg_top5 = 0
        top_blocks = []
        bottom_blocks = []
        optimal_count = 0

    grade_dist = {"A": 0, "B": 0, "C": 0, "D": 0, "F": 0}
    for block in scored_blocks:
        grade_dist[block["grade"]] += 1

    return {
        "url": url,
        "total_blocks_analyzed": len(scored_blocks),
        "average_citability_score": round(avg_score, 1),
        "average_all": round(avg_score, 1),
        "average_top5": round(avg_top5, 1),
        "optimal_length_passages": optimal_count,
        "grade_distribution": grade_dist,
        "top_5_citable": top_blocks,
        "bottom_5_citable": bottom_blocks,
        "all_blocks": scored_blocks,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Analyze content blocks on a web page for AI citability."
    )
    ap.add_argument("url", help="Target http/https URL")
    ap.add_argument("--timeout", type=int, default=30, help="Request timeout (s)")
    args = ap.parse_args(argv)

    result = analyze_page_citability(args.url, timeout=args.timeout)
    print(json.dumps(result, indent=2, default=str))
    return 1 if "error" in result else 0


if __name__ == "__main__":
    sys.exit(main())
