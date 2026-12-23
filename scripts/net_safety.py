"""
net_safety.py — Shared pure-stdlib URL scheme & SSRF guard for local-seo-geo.

Enforces:
  1. Only http:// and https:// URLs are allowed (blocks file://, ftp://, etc.).
  2. Rejects localhost / .local / .internal hostnames and any DNS resolution
     returning non-public IPs (loopback, RFC1918 private, link-local/IMDS
     169.254.0.0/16, CGNAT 100.64.0.0/10, IPv6 ULA/link-local, IPv4-mapped IPv6).
  3. Validates every redirect hop manually instead of blind allow_redirects=True,
     with optional same-origin enforcement across redirect chains.
"""

import ipaddress
import socket
import urllib.error
import urllib.request
from urllib.parse import urljoin, urlparse

ALLOWED_SCHEMES = ("http", "https")
REDIRECT_STATUSES = (301, 302, 303, 307, 308)
_CGNAT_NET = ipaddress.IPv4Network("100.64.0.0/10")
_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal")
_BLOCKED_HOSTS = {"localhost", "localhost.localdomain", "metadata.google.internal"}


class UnsafeURLError(ValueError):
    """Raised when a URL violates scheme, SSRF, origin, or redirect policies."""


def validate_scheme(url):
    """Verify URL uses http/https with a non-empty hostname. Returns ParseResult."""
    if not isinstance(url, str) or not url.strip():
        raise UnsafeURLError("Empty URL is not allowed.")
    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UnsafeURLError(
            f"Unsupported URL scheme: {parsed.scheme!r}. Only http and https are allowed."
        )
    if not parsed.hostname:
        raise UnsafeURLError(f"URL is missing a valid hostname: {url!r}")
    return parsed


def is_blocked_ip(ip_str):
    """Return True if ip_str is non-global / loopback / private / link-local / CGNAT."""
    cleaned = ip_str.split("%", 1)[0]
    try:
        ip = ipaddress.ip_address(cleaned)
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return True
    if isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT_NET:
        return True
    return False


def _default_resolver(hostname, port):
    infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


def validate_url(url, *, same_origin_netloc=None, resolver=None):
    """Validate URL scheme, hostname, optional same-origin, and resolved public IPs."""
    parsed = validate_scheme(url)
    if same_origin_netloc is not None:
        if parsed.netloc.lower() != same_origin_netloc.lower():
            raise UnsafeURLError(
                f"Cross-origin URL blocked: {parsed.netloc!r} != {same_origin_netloc!r}"
            )

    host = parsed.hostname.rstrip(".").lower()
    if host in _BLOCKED_HOSTS or any(host.endswith(s) for s in _BLOCKED_HOST_SUFFIXES):
        raise UnsafeURLError(f"Blocked internal/local hostname: {parsed.hostname!r}")

    # Fast-path literal IP check before DNS lookup
    try:
        literal_ip = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        literal_ip = None
    if literal_ip is not None:
        if is_blocked_ip(str(literal_ip)):
            raise UnsafeURLError(f"Blocked non-public IP address: {literal_ip}")
        return parsed

    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    resolve_fn = resolver or _default_resolver
    try:
        ips = resolve_fn(host, port)
    except OSError as exc:
        raise UnsafeURLError(f"DNS resolution failed for {parsed.hostname!r}: {exc}") from exc

    if not ips:
        raise UnsafeURLError(f"DNS resolution returned no addresses for {parsed.hostname!r}")

    for ip_str in ips:
        if is_blocked_ip(ip_str):
            raise UnsafeURLError(
                f"Blocked non-public IP {ip_str} resolved for host {parsed.hostname!r}"
            )
    return parsed


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def safe_urllib_get(
    url,
    *,
    headers=None,
    timeout=15,
    max_redirects=5,
    max_bytes=2_000_000,
    same_origin_only=False,
    origin_netloc=None,
    resolver=None,
):
    """Fetch URL with urllib, validating scheme and public IPs on every redirect hop.

    Returns (status_code, body_text, final_url, redirect_chain).
    Raises UnsafeURLError on policy violation.
    """
    current_url = url
    expected_netloc = origin_netloc
    if same_origin_only and expected_netloc is None:
        expected_netloc = validate_scheme(url).netloc

    opener = urllib.request.build_opener(_NoRedirectHandler())
    redirect_chain = []

    for hop in range(max_redirects + 1):
        validate_url(
            current_url,
            same_origin_netloc=expected_netloc if same_origin_only else None,
            resolver=resolver,
        )
        req = urllib.request.Request(current_url, headers=headers or {})
        try:
            with opener.open(req, timeout=timeout) as resp:
                raw = resp.read(max_bytes)
                return resp.status, raw.decode("utf-8", errors="replace"), current_url, redirect_chain
        except urllib.error.HTTPError as exc:
            if exc.code in REDIRECT_STATUSES and exc.headers.get("Location"):
                if hop >= max_redirects:
                    raise UnsafeURLError(f"Too many redirects (>{max_redirects}) for {url}")
                location = exc.headers.get("Location")
                redirect_chain.append({"url": current_url, "status": exc.code})
                current_url = urljoin(current_url, location)
                continue
            try:
                raw = exc.read(min(max_bytes, 200_000))
                body = raw.decode("utf-8", errors="replace")
            except Exception:
                body = ""
            return exc.code, body, current_url, redirect_chain

    raise UnsafeURLError(f"Too many redirects (>{max_redirects}) for {url}")


def safe_requests_get(
    url,
    *,
    headers=None,
    timeout=30,
    max_redirects=5,
    same_origin_only=False,
    origin_netloc=None,
    resolver=None,
    requester=None,
):
    """Fetch URL with requests, validating scheme and public IPs on every redirect hop.

    Returns (response, redirect_chain).
    Raises UnsafeURLError on policy violation.
    """
    if requester is None:
        import requests
        requester = requests

    current_url = url
    expected_netloc = origin_netloc
    if same_origin_only and expected_netloc is None:
        expected_netloc = validate_scheme(url).netloc

    redirect_chain = []
    for hop in range(max_redirects + 1):
        validate_url(
            current_url,
            same_origin_netloc=expected_netloc if same_origin_only else None,
            resolver=resolver,
        )
        resp = requester.get(
            current_url,
            headers=headers,
            timeout=timeout,
            allow_redirects=False,
        )
        if resp.status_code in REDIRECT_STATUSES and resp.headers.get("Location"):
            if hop >= max_redirects:
                raise UnsafeURLError(f"Too many redirects (>{max_redirects}) for {url}")
            redirect_chain.append({"url": current_url, "status": resp.status_code})
            current_url = urljoin(current_url, resp.headers["Location"])
            continue
        return resp, redirect_chain

    raise UnsafeURLError(f"Too many redirects (>{max_redirects}) for {url}")
