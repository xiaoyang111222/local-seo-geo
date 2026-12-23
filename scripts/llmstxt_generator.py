#!/usr/bin/env python3
# Copyright (c) 2026 Zubair Trabzada (MIT License)
# 来源：改编自 geo-seo-claude @ 989cae01e8ebbc42a9ec798eb9e7cb423f5ec89c 的 scripts/llmstxt_generator.py。
# 归属与完整 MIT 许可证见本技能包 NOTICE.md。
# 本地补丁（2026-12-23）：
# - 全路径接入 net_safety 防 file:// 与 SSRF（内页抓描述强制同源重定向校验）；
# - 改用标准库 html.parser（去除 lxml 依赖）；
# - generate_llmstxt() 校验 HTTP 200（避免对 500 页生成脏文件），并删除凭空编造的
#   contact@ 邮箱（仅在页面实际存在 mailto: 链接时写入）；
# - 修复 validate_llmstxt() 链接正则支持 `-` 与 `*` 列表项且避免贪婪匹配；新增离线
#   validate_llmstxt_content() 供测试；补齐 argparse CLI 与非零错误退出码。
# ---
"""
llms.txt Generator — Creates and validates llms.txt files for AI crawler guidance.

Note: Google Search officially does not use llms.txt (see
references/google-ai-optimization-guide.md). Use llms.txt for non-Google
AI toolchains and crawlers where relevant.

Usage (from repository root):
  python3 scripts/llmstxt_generator.py <url> [validate|generate]
"""

import argparse
import json
import os
import re
import sys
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
import net_safety  # noqa: E402

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

LINK_LINE_RE = re.compile(r"(?m)^\s*[-*]\s+\[[^\]]+\]\([^)\s]+\)")


def validate_llmstxt_content(content: str, url: str = "local://llms.txt") -> dict:
    """Validate raw llms.txt Markdown content offline."""
    result = {
        "url": url,
        "exists": True,
        "format_valid": False,
        "has_title": False,
        "has_description": False,
        "has_sections": False,
        "has_links": False,
        "section_count": 0,
        "link_count": 0,
        "content": content,
        "issues": [],
        "suggestions": [],
    }

    lines = (content or "").strip().splitlines()

    if lines and lines[0].startswith("# "):
        result["has_title"] = True
    else:
        result["issues"].append("Missing title (should start with '# Site Name')")

    for line in lines:
        if line.startswith("> "):
            result["has_description"] = True
            break
    if not result["has_description"]:
        result["issues"].append("Missing description (use '> Brief description')")

    sections = [line for line in lines if line.startswith("## ")]
    result["section_count"] = len(sections)
    result["has_sections"] = len(sections) > 0
    if not result["has_sections"]:
        result["issues"].append("No sections found (use '## Section Name')")

    links = LINK_LINE_RE.findall(content or "")
    result["link_count"] = len(links)
    result["has_links"] = len(links) > 0
    if not result["has_links"]:
        result["issues"].append(
            "No page links found (use '- [Page Title](url): Description')"
        )

    result["format_valid"] = (
        result["has_title"]
        and result["has_description"]
        and result["has_sections"]
        and result["has_links"]
    )

    if result["link_count"] < 5:
        result["suggestions"].append("Consider adding more key pages (aim for 10-20)")
    if result["section_count"] < 2:
        result["suggestions"].append("Add more sections to organize content types")
    if "contact" not in (content or "").lower():
        result["suggestions"].append("Add a Contact section if the site publishes contact info")
    if "key fact" not in (content or "").lower() and "about" not in (content or "").lower():
        result["suggestions"].append("Add key facts about your business/service")

    return result


def validate_llmstxt(url: str, timeout: int = 15) -> dict:
    """Check if llms.txt exists and validate its format."""
    result = {
        "_data_boundary": "untrusted_external_page_content",
        "url": None,
        "exists": False,
        "format_valid": False,
        "has_title": False,
        "has_description": False,
        "has_sections": False,
        "has_links": False,
        "section_count": 0,
        "link_count": 0,
        "content": "",
        "issues": [],
        "suggestions": [],
        "full_version": {
            "url": None,
            "exists": False,
        },
    }

    try:
        parsed = net_safety.validate_scheme(url)
    except net_safety.UnsafeURLError as e:
        result["error"] = str(e)
        result["issues"].append(str(e))
        return result

    base_url = f"{parsed.scheme}://{parsed.netloc}"
    llms_url = f"{base_url}/llms.txt"
    llms_full_url = f"{base_url}/llms-full.txt"
    result["url"] = llms_url
    result["full_version"]["url"] = llms_full_url

    try:
        response, _ = net_safety.safe_requests_get(
            llms_url, headers=DEFAULT_HEADERS, timeout=timeout
        )
        if response.status_code == 200:
            checked = validate_llmstxt_content(response.text, url=llms_url)
            result.update(checked)
        else:
            result["issues"].append(f"llms.txt returned status {response.status_code}")
    except net_safety.UnsafeURLError as e:
        result["error"] = str(e)
        result["issues"].append(str(e))
        return result
    except Exception as e:
        result["error"] = f"Error fetching llms.txt: {str(e)}"
        result["issues"].append(result["error"])
        return result

    try:
        full_resp, _ = net_safety.safe_requests_get(
            llms_full_url, headers=DEFAULT_HEADERS, timeout=timeout
        )
        if full_resp.status_code == 200:
            result["full_version"]["exists"] = True
    except Exception:
        pass

    return result


def _extract_mailto(soup) -> str:
    """Return the first real mailto: address published on the page, or ''."""
    for link in soup.find_all("a", href=True):
        href = link["href"].strip()
        if href.lower().startswith("mailto:"):
            addr = href[7:].split("?", 1)[0].strip()
            if "@" in addr and "." in addr.split("@", 1)[-1]:
                return addr
    return ""


def generate_llmstxt(url: str, max_pages: int = 30, timeout: int = 30) -> dict:
    """Generate an llms.txt draft by crawling same-origin links on the homepage."""
    result = {
        "generated_llmstxt": "",
        "generated_llmstxt_full": "",
        "pages_analyzed": 0,
        "sections": {},
    }

    try:
        parsed = net_safety.validate_scheme(url)
    except net_safety.UnsafeURLError as e:
        result["error"] = str(e)
        return result

    base_url = f"{parsed.scheme}://{parsed.netloc}"

    try:
        response, _ = net_safety.safe_requests_get(
            url, headers=DEFAULT_HEADERS, timeout=timeout
        )
        if response.status_code != 200:
            result["error"] = f"Homepage returned HTTP {response.status_code}"
            return result
        soup = BeautifulSoup(response.text, "html.parser")
    except Exception as e:
        result["error"] = f"Failed to fetch homepage: {str(e)}"
        return result

    title = soup.find("title")
    site_name = (
        title.get_text(strip=True).split("|")[0].split("-")[0].strip()
        if title
        else parsed.netloc
    )
    meta_desc = soup.find("meta", attrs={"name": "description"})
    site_description = (
        meta_desc.get("content", "").strip()
        if meta_desc and meta_desc.get("content")
        else f"Official website of {site_name}"
    )
    published_email = _extract_mailto(soup)

    pages = {
        "Main Pages": [],
        "Products & Services": [],
        "Resources & Blog": [],
        "Company": [],
        "Support": [],
    }

    seen_urls = set()
    for link in soup.find_all("a", href=True):
        href = urljoin(base_url, link["href"])
        link_text = re.sub(r"\s+", " ", link.get_text(" ", strip=True)).strip()

        if not link_text or len(link_text) < 2:
            continue

        parsed_href = urlparse(href)
        if parsed_href.scheme not in ("http", "https"):
            continue
        if parsed_href.netloc.lower() != parsed.netloc.lower():
            continue
        if href in seen_urls:
            continue
        if any(ext in parsed_href.path.lower() for ext in [".pdf", ".jpg", ".png", ".gif", ".css", ".js"]):
            continue
        if "#" in href and href.split("#")[0] in seen_urls:
            continue

        seen_urls.add(href)
        path = parsed_href.path.lower()
        page_entry = {"url": href, "title": link_text}

        if any(kw in path for kw in ["/pricing", "/feature", "/product", "/solution", "/demo"]):
            pages["Products & Services"].append(page_entry)
        elif any(kw in path for kw in ["/blog", "/article", "/resource", "/guide", "/learn", "/docs", "/documentation"]):
            pages["Resources & Blog"].append(page_entry)
        elif any(kw in path for kw in ["/about", "/team", "/career", "/contact", "/press", "/partner"]):
            pages["Company"].append(page_entry)
        elif any(kw in path for kw in ["/help", "/support", "/faq", "/status"]):
            pages["Support"].append(page_entry)
        elif path in ["/", ""] or any(kw in path for kw in ["/home", "/index"]):
            if href != base_url and href != base_url + "/":
                pages["Main Pages"].append(page_entry)
        else:
            pages["Main Pages"].append(page_entry)

        if len(seen_urls) >= max_pages:
            break

    result["pages_analyzed"] = len(seen_urls)

    contact_lines = [
        "## Contact",
        f"- Website: {base_url}",
    ]
    if published_email:
        contact_lines.append(f"- Email: {published_email}")
    contact_lines.append("")

    # Concise llms.txt
    llms_lines = [
        f"# {site_name}",
        f"> {site_description}",
        "",
    ]
    for section, section_pages in pages.items():
        if section_pages:
            llms_lines.append(f"## {section}")
            for page in section_pages[:10]:
                llms_lines.append(f"- [{page['title']}]({page['url']})")
            llms_lines.append("")
    llms_lines.extend(contact_lines)
    result["generated_llmstxt"] = "\n".join(llms_lines)

    # Detailed llms-full.txt (same-origin redirect guard enforced on every hop)
    full_lines = [
        f"# {site_name}",
        f"> {site_description}",
        "",
    ]
    for section, section_pages in pages.items():
        if section_pages:
            full_lines.append(f"## {section}")
            for page in section_pages:
                try:
                    page_resp, _ = net_safety.safe_requests_get(
                        page["url"],
                        headers=DEFAULT_HEADERS,
                        timeout=min(timeout, 10),
                        same_origin_only=True,
                        origin_netloc=parsed.netloc,
                    )
                    if page_resp.status_code != 200:
                        full_lines.append(f"- [{page['title']}]({page['url']})")
                        continue
                    page_soup = BeautifulSoup(page_resp.text, "html.parser")
                    page_meta = page_soup.find("meta", attrs={"name": "description"})
                    page_desc = (
                        page_meta.get("content", "").strip()
                        if page_meta and page_meta.get("content")
                        else ""
                    )
                    if page_desc:
                        full_lines.append(
                            f"- [{page['title']}]({page['url']}): {page_desc}"
                        )
                    else:
                        full_lines.append(f"- [{page['title']}]({page['url']})")
                except Exception:
                    full_lines.append(f"- [{page['title']}]({page['url']})")
            full_lines.append("")
    full_lines.extend(contact_lines)

    result["generated_llmstxt_full"] = "\n".join(full_lines)
    result["sections"] = {k: len(v) for k, v in pages.items()}

    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Validate or generate llms.txt for a website."
    )
    ap.add_argument("url", help="Target http/https URL")
    ap.add_argument(
        "mode",
        nargs="?",
        default="validate",
        choices=["validate", "generate"],
        help="Operation mode (default: validate)",
    )
    ap.add_argument(
        "--max-pages",
        type=int,
        default=30,
        help="Max internal links to analyze in generate mode (default: 30)",
    )
    ap.add_argument("--timeout", type=int, default=30, help="Request timeout (s)")
    args = ap.parse_args(argv)

    if args.mode == "validate":
        data = validate_llmstxt(args.url, timeout=args.timeout)
    else:
        data = generate_llmstxt(
            args.url, max_pages=args.max_pages, timeout=args.timeout
        )

    print(json.dumps(data, indent=2, default=str))
    return 1 if "error" in data else 0


if __name__ == "__main__":
    sys.exit(main())
