"""content_extractor.py - fetch pages safely (SSRF-guarded) and extract the main text."""
import ipaddress
import socket
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse

import requests
import trafilatura

TIMEOUT = 10
MAX_BYTES = 2_000_000
MAX_CHARS = 6000
MAX_REDIRECTS = 3
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; ProductivityAgent/1.0)"}


def is_public_url(url: str) -> bool:
    """http(s) only, and the host must resolve to public IPs (blocks localhost/LAN/metadata)."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    try:
        infos = socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80),
                                   proto=socket.IPPROTO_TCP)
        return bool(infos) and all(ipaddress.ip_address(i[4][0]).is_global for i in infos)
    except (socket.gaierror, ValueError):
        return False


def _fetch(url: str) -> str:
    for _ in range(MAX_REDIRECTS + 1):
        if not is_public_url(url):
            raise ValueError("URL is not a public http(s) address")
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT, stream=True, allow_redirects=False)
        if r.status_code in (301, 302, 303, 307, 308):
            url = urljoin(url, r.headers.get("Location", ""))
            r.close()
            continue
        try:
            r.raise_for_status()
            ctype = r.headers.get("Content-Type", "").lower()
            if "html" not in ctype and "text" not in ctype:
                raise ValueError(f"unsupported content type: {ctype or 'unknown'}")
            data = b""
            for chunk in r.iter_content(65536):
                data += chunk
                if len(data) > MAX_BYTES:
                    break
            return data.decode(r.encoding or "utf-8", errors="ignore")
        finally:
            r.close()
    raise ValueError("too many redirects")


def extract_content(url: str) -> dict:
    try:
        html = _fetch(url)
        text = trafilatura.extract(html, include_comments=False, include_tables=True, favor_recall=True)
        if not text:
            raise ValueError("no readable content")
        meta = trafilatura.extract_metadata(html)
        return {"url": url, "title": getattr(meta, "title", None) or "", "text": text[:MAX_CHARS], "error": None}
    except Exception as e:
        return {"url": url, "title": "", "text": "", "error": str(e)[:200]}


def extract_many(urls: list[str]) -> dict[str, dict]:
    with ThreadPoolExecutor(max_workers=min(len(urls), 5) or 1) as pool:
        return dict(zip(urls, pool.map(extract_content, urls)))
