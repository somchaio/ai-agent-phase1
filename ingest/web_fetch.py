# Gemini 4 Argon ingest/web_fetch.py 
from __future__ import annotations

import ipaddress
import re
import os
import socket
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urljoin, urlparse, urlunparse

import httpx
import trafilatura

DEFAULT_UA = "Mozilla/5.0 (compatible; AIAgentBot/0.1)"
MAX_REDIRECTS = 5
MAX_BYTES = 5 * 1024 * 1024  # 5 MB

# รูปแบบ URL หน้าเนื้อหาข่าว และลิงก์ดาวน์โหลดไฟล์แนบของเว็บหน่วยงาน
DETAIL_URL_RE = re.compile(
    r"(/news[a-z_]*/detail/\d+/data\.html$"
    r"|/(?:news[a-z_]*|announce[a-z_]*|law[a-z_]*|plan[a-z_]*|procurement|pr|article|post|press|notice)/"
    r"(?:detail|view|read|item|show|content|\d{2,})(?:/|$|\?|\.html?|\.php))",
    re.I,
)
ATTACHMENT_URL_RE = re.compile(
    r"(/download/\?|\.pdf$|\.docx?$|\.xlsx?$|\.pptx?$|/attachment/|/dl/)", re.I
)
HREF_RE = re.compile(r'<a\b[^>]*?\bhref=["\']([^"\'#]+)["\']', re.I)
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)

class FetchError(Exception):
    """เกิดข้อผิดพลาดในการดึงหน้าเว็บ หรือถูกบล็อกตามนโยบายความปลอดภัย"""

class BlockedByRobots(FetchError):
    """URL หรือปลายทางหลัง Redirect ถูกบล็อกโดย robots.txt"""
    def __init__(self, url: str, redirected_from: str | None = None):
        self.url = url
        self.redirected_from = redirected_from
        msg = f"Blocked by robots.txt: {url}"
        if redirected_from and redirected_from != url:
            msg += f" (redirected from {redirected_from})"
        super().__init__(msg)

class BlockedBySSRF(FetchError):
    """URL ชี้ไปยัง IP ภายในหรือ Scheme ที่ไม่อนุญาต"""

@dataclass
class FetchResult:
    url: str                  # URL สุดท้ายหลัง Redirect
    original_url: str         # URL ต้นทางก่อน Redirect
    status_code: int
    content_type: str
    title: str = ""
    text: str = ""            # ข้อความที่สกัดแล้ว (สำหรับหน้าเนื้อหา)
    html: str = ""            # HTML ดิบ (สำหรับหาลิงก์ต่อ)
    links: list[str] = field(default_factory=list)
    attachment_links: list[str] = field(default_factory=list)
    etag: str = ""
    last_modified: str = ""
    not_modified: bool = False
    raw_bytes: bytes = b""
    filename_hint: str = ""

def is_safe_ip(ip_str: str) -> bool:
    """คืนค่า True เฉพาะ Public IP เท่านั้น (บล็อก loopback, private, link-local, multicast)"""
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )

def validate_url_ssrf(
    url: str,
    resolver: Callable[[str], list[str]] | None = None,
) -> str:
    """ตรวจสอบว่า URL ใช้ http/https และไม่ได้ชี้ไปยัง IP ภายใน"""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise BlockedBySSRF(f"Unsupported scheme: {parsed.scheme!r}")
    host = parsed.hostname
    if not host:
        raise BlockedBySSRF("Missing hostname")
    if host.lower() == "localhost":
        raise BlockedBySSRF("Blocked hostname: localhost")

    # กรณีระบุเป็น IP ตรง ๆ
    try:
        ipaddress.ip_address(host)
        ips = [host]
    except ValueError:
        if resolver is not None:
            ips = resolver(host)
        else:
            try:
                infos = socket.getaddrinfo(host, None)
                ips = list({info[4][0] for info in infos})
            except socket.gaierror as e:
                raise FetchError(f"DNS resolution failed for {host}: {e}") from e

    if not ips:
        raise BlockedBySSRF(f"No IP resolved for {host}")

    for ip_str in ips:
        if not is_safe_ip(ip_str):
            raise BlockedBySSRF(f"Blocked internal/non-public IP: {ip_str} ({host})")

    return url

def normalize_url(base_url: str, href: str) -> str | None:
    """แปลงลิงก์สัมพัทธ์เป็น URL เต็ม และตัด fragment (#...) ออก"""
    href = href.strip()
    if not href or href.startswith(("javascript:", "mailto:", "tel:")):
        return None
    full = urljoin(base_url, href)
    p = urlparse(full)
    if p.scheme not in ("http", "https"):
        return None
    clean = urlunparse((p.scheme, p.netloc.lower(), p.path or "/", p.params, p.query, ""))
    return clean

def extract_links(base_url: str, html: str, same_domain_only: bool = True) -> tuple[list[str], list[str]]:
    """แยก (page_links, attachment_links) ออกจาก HTML"""
    base_host = urlparse(base_url).netloc.lower()
    pages: list[str] = []
    attachments: list[str] = []
    seen: set[str] = set()
    for m in HREF_RE.finditer(html):
        norm = normalize_url(base_url, m.group(1))
        if not norm or norm in seen:
            continue
        if same_domain_only and urlparse(norm).netloc.lower() != base_host:
            continue
        seen.add(norm)
        if ATTACHMENT_URL_RE.search(norm):
            attachments.append(norm)
        else:
            pages.append(norm)

    return pages, attachments

def extract_title(html: str) -> str:
    m = TITLE_RE.search(html)
    if not m:
        return ""
    return re.sub(r"\s+", " ", m.group(1)).strip()

_CONTENT_DISP_FILENAME_RE = re.compile(r'filename\*?=(?:UTF-8\'\')?["\']?([^"\';\r\n]+)', re.I)

def _guess_attachment_filename(url: str, content_disp: str, content_type: str) -> str:
    from urllib.parse import unquote
    if content_disp:
        m = _CONTENT_DISP_FILENAME_RE.search(content_disp)
        if m:
            return os.path.basename(unquote(m.group(1).strip()))
    path_name = os.path.basename(unquote(urlparse(url).path or ""))
    if "." in path_name:
        return path_name
    ext_map = {
        "application/pdf": ".pdf",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    }
    ext = ext_map.get(content_type, "")
    return f"attachment{ext}" if ext else ""

def fetch_page(
    url: str,
    *,
    is_allowed: Callable[[str], bool] | None = None,
    client: httpx.Client | None = None,
    resolver: Callable[[str], list[str]] | None = None,
    user_agent: str = DEFAULT_UA,
    timeout: float = 15.0,
    etag: str = "",
    last_modified: str = "",
    max_bytes: int = MAX_BYTES,
) -> FetchResult:
    """
    ดึงหน้าเว็บหรือไฟล์แนบพร้อมตรวจ SSRF และ robots.txt ทุกก้าวของ Redirect
    รองรับ Conditional GET (If-None-Match / If-Modified-Since -> HTTP 304)
    """
    import os
    original_url = url
    current_url = url

    own_client = client is None
    if own_client:
        client = httpx.Client(
            headers={"User-Agent": user_agent},
            timeout=timeout,
            follow_redirects=False,
        )
    cond_headers: dict[str, str] = {}
    if etag:
        cond_headers["If-None-Match"] = etag
    if last_modified:
        cond_headers["If-Modified-Since"] = last_modified
    try:
        for step in range(MAX_REDIRECTS + 1):
            validate_url_ssrf(current_url, resolver=resolver)
            if is_allowed is not None and not is_allowed(current_url):
                raise BlockedByRobots(current_url, redirected_from=original_url)

            req_hdrs = cond_headers if step == 0 and cond_headers else None
            resp = client.get(current_url, headers=req_hdrs, follow_redirects=False)

            if resp.status_code == 304:
                return FetchResult(
                    url=current_url,
                    original_url=original_url,
                    status_code=304,
                    content_type="",
                    etag=resp.headers.get("etag", etag),
                    last_modified=resp.headers.get("last-modified", last_modified),
                    not_modified=True,
                )
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("location")
                if not loc:
                    raise FetchError(f"Redirect ({resp.status_code}) without Location header")
                current_url = urljoin(current_url, loc)
                continue
            if resp.status_code >= 400:
                raise FetchError(f"HTTP {resp.status_code} for {current_url}")
            content_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            resp_etag = resp.headers.get("etag", "")
            resp_lm = resp.headers.get("last-modified", "")
            raw = resp.content[:max_bytes]

            if "text/html" not in content_type and content_type != "":
                fname_hint = _guess_attachment_filename(
                    current_url,
                    resp.headers.get("content-disposition", ""),
                    content_type,
                )
                return FetchResult(
                    url=current_url,
                    original_url=original_url,
                    status_code=resp.status_code,
                    content_type=content_type,
                    etag=resp_etag,
                    last_modified=resp_lm,
                    raw_bytes=raw,
                    filename_hint=fname_hint,
                )

            html = raw.decode(resp.encoding or "utf-8", errors="replace")
            title = extract_title(html)
            pages, attachments = extract_links(current_url, html, same_domain_only=True)

            text = trafilatura.extract(
                html,
                url=current_url,
                favor_precision=True,
                include_links=False,
                include_comments=False,
                include_tables=True,
            ) or ""

            # หากในหน้ามีตาราง <table> หรือ trafilatura ดึงข้อความได้สั้นผิดปกติ ให้ใช้ตัวสกัดสะอาดจาก extract.py เสริม
            if "<table" in html.lower() or len(text.strip()) < 80:
                try:
                    from extract import extract_clean_html_content
                    bs_title, bs_text, _ = extract_clean_html_content(html)
                    if not title and bs_title:
                        title = bs_title
                    if "| ---" in bs_text or len(bs_text) > len(text):
                        text = bs_text
                except Exception:
                    pass

            if title and title not in text[:300]:
                text = f"{title}\n\n{text}".strip()

            if attachments:
                att_lines = "\n".join(f"- {a}" for a in attachments)
                text = f"{text}\n\nไฟล์แนบ:\n{att_lines}".strip()

            return FetchResult(
                url=current_url,
                original_url=original_url,
                status_code=resp.status_code,
                content_type=content_type or "text/html",
                title=title,
                text=text,
                html=html,
                links=pages,
                attachment_links=attachments,
                etag=resp_etag,
                last_modified=resp_lm,
            )

        raise FetchError(f"Too many redirects (>{MAX_REDIRECTS}) starting from {original_url}")
    finally:
        if own_client:
            client.close()

def _sanitize_domain_filename(host: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9.-]", "_", host.lower()).replace(".", "_")
    return f"{clean}_robots.txt"


def probe_domain(
    target_url: str,
    *,
    save_dir: str | None = None,
    client: httpx.Client | None = None,
    resolver: Callable[[str], list[str]] | None = None,
    timeout: float = 15.0,
) -> dict:
    """
    ตรวจสอบโดเมนและหน้าเว็บเป้าหมาย:
    1. ดึง /robots.txt และบันทึกไฟล์ชื่อ <domain>_robots.txt ลงใน save_dir (ค่าเริ่มต้น ./data/robots)
    2. วิเคราะห์กฎ Allow/Disallow สำหรับบอท และตรวจว่าดึงเนื้อหาหน้าเว็บด้วย HTTP ปกติได้หรือไม่ + มีไฟล์แนบ PDF กี่รายการ
    """
    import os
    from ingest.robots import BOT_NAME, USER_AGENT, Robots
    from providers import get_env

    if not target_url.startswith(("http://", "https://")):
        target_url = "https://" + target_url.lstrip("/")

    validate_url_ssrf(target_url, resolver=resolver)
    parsed = urlparse(target_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    host = parsed.netloc.lower()

    robots_dir = save_dir or get_env("ROBOTS_DIR", "./data/robots") or "./data/robots"
    os.makedirs(robots_dir, exist_ok=True)
    saved_filename = _sanitize_domain_filename(host)
    saved_path = os.path.join(robots_dir, saved_filename)

    own_client = client is None
    if own_client:
        client = httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=timeout, follow_redirects=True)

    try:
        # 1. ดึงและบันทึก robots.txt
        robots_url = f"{origin}/robots.txt"
        validate_url_ssrf(robots_url, resolver=resolver)
        r_resp = client.get(robots_url)
        robots_status = r_resp.status_code
        robots_text = r_resp.text if 200 <= robots_status < 300 else ""

        if robots_text:
            with open(saved_path, "w", encoding="utf-8") as f:
                f.write(robots_text)
        else:
            with open(saved_path, "w", encoding="utf-8") as f:
                f.write(f"# HTTP {robots_status} (ไม่มีไฟล์ robots.txt หรือเข้าถึงไม่ได้)\n")

        robots = Robots.from_response(robots_status, robots_text)
        can_fetch_target = robots.can_fetch(target_url)

        # รวบรวมสรุปกฎใน robots.txt สำหรับกลุ่มที่ตรงกับบอทของเรา
        allow_rules: list[str] = []
        disallow_rules: list[str] = []
        for g in robots._groups_for(BOT_NAME):
            for rule in g.rules:
                if rule.allow:
                    allow_rules.append(rule.pattern)
                else:
                    disallow_rules.append(rule.pattern)

        # 2. ทดสอบดึงหน้า target_url
        page_resp = client.get(target_url)
        final_url = str(page_resp.url)
        html = page_resp.text if "text/html" in page_resp.headers.get("content-type", "").lower() else ""
        text = trafilatura.extract(html, url=final_url, favor_precision=True) or "" if html else ""
        pages, attachments = extract_links(final_url, html, same_domain_only=False) if html else ([], [])
        pdf_links = [a for a in attachments if ".pdf" in a.lower() or "/download/" in a.lower()]

        spa_markers = ("__NEXT_DATA__", "ng-app", "data-reactroot", 'id="app"', 'id="root"')
        spa_hints = [k for k in spa_markers if k in html]

        return {
            "domain": host,
            "target_url": target_url,
            "final_url": final_url,
            "robots_status": robots_status,
            "saved_robots_file": saved_path,
            "can_fetch_target": can_fetch_target,
            "crawl_delay": robots.crawl_delay(),
            "allow_rules": allow_rules[:30],
            "disallow_rules": disallow_rules[:30],
            "page_status": page_resp.status_code,
            "text_chars": len(text),
            "text_sample": text[:300].strip(),
            "same_domain_links_count": len(pages),
            "attachment_count": len(attachments),
            "pdf_links": pdf_links[:15],
            "spa_hints": spa_hints,
        }
    finally:
        if own_client:
            client.close()
