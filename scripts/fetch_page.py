#!/usr/bin/env python3
# Copyright (c) 2026 Zubair Trabzada (MIT License)
# 来源：改编自 geo-seo-claude @ 989cae01e8ebbc42a9ec798eb9e7cb423f5ec89c 的 scripts/fetch_page.py。
# 归属与完整 MIT 许可证见本技能包 NOTICE.md。
# 本地补丁（2026-12-23）：
# - 移除内置重复爬虫列表与手写 robots 解析器，统一复用 data/ai-crawlers.json 与 ai_probe.py
#   的 RFC 9309 解析逻辑（单一事实源）；
# - 全路径接入 net_safety 防 file:// 与 SSRF（含子 sitemap 同源与重定向逐跳校验）；
# - HTML 改用 html.parser、sitemap XML 改用标准库 xml.etree.ElementTree（去除 lxml 依赖与警告）；
# - 修复 extract_content_blocks 词粘连、嵌套双计、tag_types 错位，区分全页 internal_links 与
#   body_internal_links，补齐 argparse CLI 与非零错误退出码。
# ---
"""
Fetch and parse web pages for GEO analysis.
Extracts HTML, text content, meta tags, headers, structured data, robots.txt,
llms.txt, sitemaps, and content blocks.

Usage (from repository root):
  python3 scripts/fetch_page.py <url> [page|robots|llms|sitemap|blocks|full]
"""

import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from urllib.parse import urljoin, urlparse

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    print(
        "ERROR: Required packages not installed. Run: pip install -r requirements.txt",
        file=sys.stderr,
    )
    sys.exit(1)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ai_probe     # noqa: E402
import net_safety   # noqa: E402

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate",
}


def _clean_element_text(element) -> str:
    raw = element.get_text(separator=" ", strip=True)
    text = re.sub(r"\s+", " ", raw)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    return text.strip()


def _extract_links(soup, base_url: str, base_domain: str):
    internal = []
    external = []
    for link in soup.find_all("a", href=True):
        href = urljoin(base_url, link["href"])
        link_text = _clean_element_text(link)
        parsed_href = urlparse(href)
        if parsed_href.scheme not in ("http", "https"):
            continue
        if parsed_href.netloc == base_domain:
            internal.append({"url": href, "text": link_text})
        else:
            external.append({"url": href, "text": link_text})
    return internal, external


def fetch_page(url: str, timeout: int = 30) -> dict:
    """Fetch a page and return structured analysis data."""
    result = {
        "_data_boundary": "untrusted_external_page_content",
        "url": url,
        "status_code": None,
        "redirect_chain": [],
        "headers": {},
        "meta_tags": {},
        "title": None,
        "description": None,
        "canonical": None,
        "h1_tags": [],
        "heading_structure": [],
        "word_count": 0,
        "text_content": "",
        "internal_links": [],
        "body_internal_links": [],
        "external_links": [],
        "images": [],
        "structured_data": [],
        "has_ssr_content": True,
        "security_headers": {},
        "errors": [],
    }

    try:
        response, redirect_chain = net_safety.safe_requests_get(
            url, headers=DEFAULT_HEADERS, timeout=timeout
        )
        result["redirect_chain"] = redirect_chain
        result["status_code"] = response.status_code
        result["headers"] = dict(response.headers)

        security_headers = [
            "Strict-Transport-Security",
            "Content-Security-Policy",
            "X-Frame-Options",
            "X-Content-Type-Options",
            "Referrer-Policy",
            "Permissions-Policy",
        ]
        for header in security_headers:
            result["security_headers"][header] = response.headers.get(header, None)

        soup = BeautifulSoup(response.text, "html.parser")

        title_tag = soup.find("title")
        result["title"] = _clean_element_text(title_tag) if title_tag else None

        for meta in soup.find_all("meta"):
            name = meta.get("name", meta.get("property", ""))
            content = meta.get("content", "")
            if name and content:
                result["meta_tags"][name.lower()] = content
                if name.lower() == "description":
                    result["description"] = content

        canonical = soup.find("link", rel="canonical")
        result["canonical"] = canonical.get("href") if canonical else None

        for level in range(1, 7):
            for heading in soup.find_all(f"h{level}"):
                text = _clean_element_text(heading)
                result["heading_structure"].append({"level": level, "text": text})
                if level == 1:
                    result["h1_tags"].append(text)

        # Structured data (JSON-LD) — extract before decompose() mutates the tree.
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                raw = script.string or script.get_text()
                data = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                result["errors"].append("Invalid JSON-LD detected")
                continue
            for node in (data if isinstance(data, list) else [data]):
                if isinstance(node, dict) and isinstance(node.get("@graph"), list):
                    result["structured_data"].extend(node["@graph"])
                else:
                    result["structured_data"].append(node)

        # SSR check — must run BEFORE decompose() mutates the tree
        js_app_roots = soup.find_all(
            id=re.compile(r"(app|root|__next|__nuxt)", re.I)
        )
        ssr_check_results = []
        for root_el in js_app_roots:
            inner_text = _clean_element_text(root_el)
            ssr_check_results.append({
                "id": root_el.get("id", "unknown"),
                "text_length": len(inner_text),
            })

        # Full-page links BEFORE decompose()
        parsed_final = urlparse(response.url or url)
        base_domain = parsed_final.netloc
        all_internal, all_external = _extract_links(soup, response.url or url, base_domain)
        result["internal_links"] = all_internal
        result["external_links"] = all_external

        # Text content — decompose non-content elements (destructive)
        for element in soup.find_all(["script", "style", "nav", "footer", "header"]):
            element.decompose()
        text = soup.get_text(separator=" ", strip=True)
        result["text_content"] = text
        result["word_count"] = len(text.split())

        # Body-only internal links AFTER decompose() (excludes nav/header/footer)
        body_internal, _ = _extract_links(soup, response.url or url, base_domain)
        result["body_internal_links"] = body_internal

        for img in soup.find_all("img"):
            result["images"].append({
                "src": img.get("src", ""),
                "alt": img.get("alt", ""),
                "width": img.get("width"),
                "height": img.get("height"),
                "loading": img.get("loading"),
            })

        if js_app_roots:
            for check in ssr_check_results:
                if check["text_length"] < 50 and result["word_count"] < 200:
                    result["has_ssr_content"] = False
                    result["errors"].append(
                        f"Possible client-side only rendering detected: "
                        f"#{check['id']} has minimal server-rendered content "
                        f"({result['word_count']} words on page)"
                    )

    except net_safety.UnsafeURLError as e:
        result["errors"].append(str(e))
    except requests.exceptions.Timeout:
        result["errors"].append(f"Timeout after {timeout} seconds")
    except requests.exceptions.ConnectionError as e:
        result["errors"].append(f"Connection error: {str(e)}")
    except Exception as e:
        result["errors"].append(f"Unexpected error: {str(e)}")

    return result


def analyze_robots_content(
    content: str, path: str = "/", crawlers_path: str = None
) -> dict:
    """Evaluate robots.txt text using data/ai-crawlers.json and ai_probe RFC 9309 parser."""
    crawlers = ai_probe.load_crawlers(crawlers_path)
    groups = ai_probe.parse_robots(content)
    sitemaps = []
    for raw in (content or "").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.lower().startswith("sitemap:"):
            sitemap_url = line.split(":", 1)[1].strip()
            if sitemap_url:
                sitemaps.append(sitemap_url)

    status_map = {}
    for crawler in crawlers:
        allowed = ai_probe.robots_allows(groups, crawler["user_agent_tokens"], path)
        status_map[crawler["name"]] = "ALLOW" if allowed else "DISALLOW"

    return {
        "ai_crawler_status": status_map,
        "cloudflare_managed": "# begin cloudflare managed content" in (content or "").lower(),
        "sitemaps": sitemaps,
    }


def fetch_robots_txt(url: str, timeout: int = 15, crawlers_path: str = None) -> dict:
    """Fetch and parse robots.txt using data/ai-crawlers.json + ai_probe RFC 9309 engine."""
    result = {
        "url": None,
        "exists": False,
        "http_status": None,
        "robots_status": None,
        "content": "",
        "ai_crawler_status": {},
        "cloudflare_managed": False,
        "sitemaps": [],
        "crawlers_source": crawlers_path or ai_probe.default_crawlers_path(),
        "errors": [],
    }

    try:
        parsed = net_safety.validate_scheme(url)
    except net_safety.UnsafeURLError as e:
        result["errors"].append(str(e))
        return result

    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
    result["url"] = robots_url

    try:
        crawlers = ai_probe.load_crawlers(crawlers_path)
        response, _ = net_safety.safe_requests_get(
            robots_url, headers=DEFAULT_HEADERS, timeout=timeout
        )
        result["http_status"] = response.status_code

        if response.status_code == 200:
            result["exists"] = True
            result["robots_status"] = "ok"
            result["content"] = response.text
            analyzed = analyze_robots_content(
                response.text, path=path, crawlers_path=crawlers_path
            )
            result["ai_crawler_status"] = analyzed["ai_crawler_status"]
            result["cloudflare_managed"] = analyzed["cloudflare_managed"]
            result["sitemaps"] = analyzed["sitemaps"]
        elif 400 <= response.status_code < 500:
            # RFC 9309 §2.3.1: 4xx means unavailable -> treated as allow
            result["robots_status"] = "refused"
            verdict = (
                "NO_ROBOTS_TXT"
                if response.status_code == 404
                else "REFUSED_TREATED_AS_ALLOW"
            )
            for crawler in crawlers:
                result["ai_crawler_status"][crawler["name"]] = verdict
        else:
            result["robots_status"] = "unavailable"
            result["errors"].append(f"Unexpected status code: {response.status_code}")

    except net_safety.UnsafeURLError as e:
        result["errors"].append(str(e))
    except Exception as e:
        result["errors"].append(f"Error fetching robots.txt: {str(e)}")

    return result


def fetch_llms_txt(url: str, timeout: int = 15) -> dict:
    """Check for llms.txt and llms-full.txt files."""
    result = {
        "_data_boundary": "untrusted_external_page_content",
        "llms_txt": {"url": None, "exists": False, "content": ""},
        "llms_full_txt": {"url": None, "exists": False, "content": ""},
        "errors": [],
    }
    try:
        parsed = net_safety.validate_scheme(url)
    except net_safety.UnsafeURLError as e:
        result["errors"].append(str(e))
        return result

    llms_url = f"{parsed.scheme}://{parsed.netloc}/llms.txt"
    llms_full_url = f"{parsed.scheme}://{parsed.netloc}/llms-full.txt"
    result["llms_txt"]["url"] = llms_url
    result["llms_full_txt"]["url"] = llms_full_url

    for key, check_url in [("llms_txt", llms_url), ("llms_full_txt", llms_full_url)]:
        try:
            response, _ = net_safety.safe_requests_get(
                check_url, headers=DEFAULT_HEADERS, timeout=timeout
            )
            if response.status_code == 200:
                result[key]["exists"] = True
                result[key]["content"] = response.text
        except net_safety.UnsafeURLError as e:
            result["errors"].append(str(e))
        except Exception as e:
            result["errors"].append(f"Error checking {check_url}: {str(e)}")

    return result


def extract_content_blocks(html: str) -> list:
    """Extract content blocks between headings for citability analysis."""
    soup = BeautifulSoup(html, "html.parser")

    for element in soup.find_all(
        ["script", "style", "nav", "footer", "header", "aside"]
    ):
        element.decompose()

    blocks = []
    current_heading = None
    current_content = []
    current_tag_types = set()

    for element in soup.find_all(
        ["h1", "h2", "h3", "h4", "h5", "h6", "p", "ul", "ol", "table", "blockquote"]
    ):
        tag = element.name

        if tag.startswith("h"):
            if current_content:
                text = "\n".join(current_content)
                blocks.append({
                    "heading": current_heading,
                    "content": text,
                    "word_count": len(text.split()),
                    "tag_types": sorted(current_tag_types),
                })
            current_heading = _clean_element_text(element)
            current_content = []
            current_tag_types = set()
        else:
            if element.find_parent(["ul", "ol", "table", "p", "blockquote"]) is not None:
                continue
            text = _clean_element_text(element)
            if text:
                current_content.append(text)
                current_tag_types.add(tag)

    if current_content:
        text = "\n".join(current_content)
        blocks.append({
            "heading": current_heading,
            "content": text,
            "word_count": len(text.split()),
            "tag_types": sorted(current_tag_types),
        })

    return blocks


def _parse_sitemap_xml(xml_text: str):
    """Parse sitemap XML via stdlib ElementTree; returns (child_sitemaps, urls)."""
    root = ET.fromstring(xml_text.strip())
    child_sitemaps = []
    page_urls = []
    for elem in root.iter():
        tag = elem.tag.rsplit("}", 1)[-1].lower()
        if tag == "sitemap":
            for child in elem:
                if child.tag.rsplit("}", 1)[-1].lower() == "loc" and child.text:
                    child_sitemaps.append(child.text.strip())
        elif tag == "url":
            for child in elem:
                if child.tag.rsplit("}", 1)[-1].lower() == "loc" and child.text:
                    page_urls.append(child.text.strip())
    return child_sitemaps, page_urls


def crawl_sitemap(url: str, max_pages: int = 50, timeout: int = 15) -> list:
    """Crawl same-origin sitemap.xml entries safely via stdlib ElementTree."""
    parsed = net_safety.validate_scheme(url)
    origin_netloc = parsed.netloc
    sitemap_urls = [
        f"{parsed.scheme}://{origin_netloc}/sitemap.xml",
        f"{parsed.scheme}://{origin_netloc}/sitemap_index.xml",
        f"{parsed.scheme}://{origin_netloc}/sitemap/",
    ]

    discovered_pages = []
    seen = set()

    for sitemap_url in sitemap_urls:
        try:
            response, _ = net_safety.safe_requests_get(
                sitemap_url,
                headers=DEFAULT_HEADERS,
                timeout=timeout,
                same_origin_only=True,
                origin_netloc=origin_netloc,
            )
            if response.status_code != 200:
                continue
            child_sitemaps, direct_urls = _parse_sitemap_xml(response.text)

            for child_url in child_sitemaps:
                if len(discovered_pages) >= max_pages:
                    break
                # Only follow same-origin http/https child sitemaps (anti-SSRF)
                try:
                    child_resp, _ = net_safety.safe_requests_get(
                        child_url,
                        headers=DEFAULT_HEADERS,
                        timeout=timeout,
                        same_origin_only=True,
                        origin_netloc=origin_netloc,
                    )
                    if child_resp.status_code == 200:
                        _, child_urls = _parse_sitemap_xml(child_resp.text)
                        for u in child_urls:
                            if u not in seen:
                                seen.add(u)
                                discovered_pages.append(u)
                            if len(discovered_pages) >= max_pages:
                                break
                except Exception:
                    continue

            for u in direct_urls:
                if len(discovered_pages) >= max_pages:
                    break
                if u not in seen:
                    seen.add(u)
                    discovered_pages.append(u)

            if discovered_pages:
                break
        except net_safety.UnsafeURLError:
            raise
        except Exception:
            continue

    return discovered_pages[:max_pages]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Fetch and analyze web pages, robots.txt, llms.txt, sitemaps, and content blocks."
    )
    ap.add_argument("url", help="Target http/https URL")
    ap.add_argument(
        "mode",
        nargs="?",
        default="page",
        choices=["page", "robots", "llms", "sitemap", "blocks", "full"],
        help="Inspection mode (default: page)",
    )
    ap.add_argument(
        "--crawlers",
        default=None,
        help="Path to data/ai-crawlers.json for robots mode",
    )
    ap.add_argument("--timeout", type=int, default=30, help="Request timeout (s)")
    args = ap.parse_args(argv)

    has_error = False
    if args.mode == "page":
        data = fetch_page(args.url, timeout=args.timeout)
        has_error = data["status_code"] is None and bool(data["errors"])
    elif args.mode == "robots":
        data = fetch_robots_txt(
            args.url, timeout=args.timeout, crawlers_path=args.crawlers
        )
        has_error = bool(data["errors"])
    elif args.mode == "llms":
        data = fetch_llms_txt(args.url, timeout=args.timeout)
        has_error = bool(data["errors"])
    elif args.mode == "sitemap":
        try:
            pages = crawl_sitemap(args.url, timeout=args.timeout)
            data = {"pages": pages, "count": len(pages)}
        except Exception as e:
            data = {"error": str(e)}
            has_error = True
    elif args.mode == "blocks":
        try:
            response, _ = net_safety.safe_requests_get(
                args.url, headers=DEFAULT_HEADERS, timeout=args.timeout
            )
            response.raise_for_status()
            data = extract_content_blocks(response.text)
        except Exception as e:
            data = {"error": str(e)}
            has_error = True
    else:  # full
        page_data = fetch_page(args.url, timeout=args.timeout)
        robots_data = fetch_robots_txt(
            args.url, timeout=args.timeout, crawlers_path=args.crawlers
        )
        llms_data = fetch_llms_txt(args.url, timeout=args.timeout)
        try:
            sitemap_data = crawl_sitemap(args.url, timeout=args.timeout)
        except Exception as e:
            sitemap_data = {"error": str(e)}
            has_error = True
        data = {
            "page": page_data,
            "robots": robots_data,
            "llms": llms_data,
            "sitemap": sitemap_data,
        }
        has_error = has_error or (
            page_data["status_code"] is None and bool(page_data["errors"])
        )

    print(json.dumps(data, indent=2, default=str))
    return 1 if has_error else 0


if __name__ == "__main__":
    sys.exit(main())
