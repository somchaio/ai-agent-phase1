"""ingest/crawler.py - Deep Web Crawler & Multi-Source Discovery (Phase 3 Round 2)
รองรับ:
1. Sitemap (/sitemap.xml + Sitemap Index) และ RSS/Atom Feed Discovery อัตโนมัติ
2. 2-Stage BFS Link Crawler กรองเฉพาะโดเมนเดียวกันและ Path หมวดประกาศที่อนุญาต (จำกัด max_depth & max_pages)
3. ดึงไฟล์แนบจริง (.pdf, .docx, .xlsx, .pptx) ที่ไม่ติด robots.txt ส่งต่อไปทำ OCR/Vector อัตโนมัติ
   ส่วนไฟล์ที่ติด robots.txt เก็บลง blocked_attachments ตามมาตรฐานความปลอดภัยเดิม
4. รองรับ Conditional HTTP Cache (ETag / Last-Modified -> HTTP 304 Not Modified)"""
from __future__ import annotations

import os
import re
import time
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urljoin, urlparse

import httpx

from ingest.web_fetch import (
    ATTACHMENT_URL_RE,
    DETAIL_URL_RE,
    BlockedByRobots,
    FetchError,
    FetchResult,
    fetch_page,
    normalize_url,
    validate_url_ssrf,
)

# หมวดหมู่มาตรฐานของเว็บไซต์ อปท./เทศบาล (ครอบคลุมทั้ง /news*, /announce, /content)
DEFAULT_SEED_PATHS: tuple[str, ...] = (
    "/news",
    "/announce",
    "/content",
    "/news_council",
    "/news_law",
    "/news_plan",
    "/news_plan_vichit",
)

def _same_site_host(host_a: str, host_b: str) -> bool:
    """เทียบโฮสต์โดยยอมรับคู่โดเมนเดียวกันที่มี/ไม่มี www. (เช่น kathucity.go.th == www.kathucity.go.th)"""
    a = (host_a or "").lower().strip()
    b = (host_b or "").lower().strip()
    if a == b:
        return True
    return a.removeprefix("www.") == b.removeprefix("www.")


ALLOWED_SECTION_RE = re.compile(
    r"^/(news|news_council|news_law|news_plan|news_plan_vichit)(/|$|\?)"
)

SUPPORTED_ATTACHMENT_EXTS = (".pdf", ".docx", ".xlsx", ".pptx")
MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024  # 15 MB ต่อไฟล์แนบ
MAX_ATTACHMENTS_PER_RUN = 25

_MIME_TO_EXT = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
}

_LISTING_QUERY_NOISE_RE = re.compile(r"(?:^|&)(?:page|p|offset|start|sort|order)=\d+", re.I)


@dataclass
class CrawledAttachment:
    source_page: str      # หน้าประกาศต้นทางที่พบไฟล์แนบนี้
    download_url: str     # URL ลิงก์ดาวน์โหลดต้นทาง
    final_url: str        # URL ปลายทางหลัง Redirect
    filename: str         # ชื่อไฟล์พร้อมนามสกุล (.pdf / .docx / .xlsx / .pptx)
    ext: str              # นามสกุลไฟล์ตัวพิมพ์เล็ก
    content: bytes        # ข้อมูลไบนารีสำหรับส่งเข้า KnowledgeBase (รวม OCR)
    etag: str = ""
    last_modified: str = ""


@dataclass
class CrawledDoc:
    url: str
    title: str
    text: str
    section: str
    attachment_links: list[str] = field(default_factory=list)
    etag: str = ""
    last_modified: str = ""


@dataclass
class BlockedAttachment:
    source_page: str      # หน้าข่าวที่พบลิงก์นี้
    download_url: str     # ลิงก์ต้นทาง เช่น /news/download/?id=...
    blocked_url: str      # ปลายทางที่ติด robots.txt เช่น /files/com_networknews/...pdf


@dataclass
class CrawlReport:
    visited_pages: int = 0
    not_modified_pages: int = 0
    discovered_from_feeds: int = 0
    documents: list[CrawledDoc] = field(default_factory=list)
    downloaded_attachments: list[CrawledAttachment] = field(default_factory=list)
    blocked_attachments: list[BlockedAttachment] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _detect_section(url: str) -> str:
    path = urlparse(url).path or "/"
    parts = [p for p in path.split("/") if p]
    return parts[0] if parts else "news"


def is_detail_url(url: str, seed_paths: tuple[str, ...] = DEFAULT_SEED_PATHS) -> bool:
    """ตรวจว่าเป็น URL หน้าเนื้อหาประกาศย่อย (ไม่ใช่หน้าสารบัญรวมหมวดหมู่)"""
    parsed = urlparse(url)
    path = (parsed.path or "").rstrip("/")
    if not path:
        return False
    if DETAIL_URL_RE.search(parsed.path or ""):
        return True

    # รองรับเว็บไซต์หน่วยงานทั่วไปที่มีลิงก์ลึกเข้าไปใต้หมวดหมู่ เช่น /announce/2569/01-procurement
    clean_seeds = {s.rstrip("/") for s in seed_paths if s.strip()}
    if path in clean_seeds:
        return False  # เป็นหน้าสารบัญหลักของหมวด
    if _LISTING_QUERY_NOISE_RE.search(parsed.query or ""):
        return False  # เป็นลิงก์แบ่งหน้า ?page=2

    for sp in clean_seeds:
        if sp and path.startswith(sp + "/"):
            tail = path[len(sp) + 1 :]
            if tail and not tail.lower().startswith(("index.", "list", "category", "tag/")):
                return True
    return False


def is_in_allowed_sections(url: str, allowed_prefixes: tuple[str, ...] = DEFAULT_SEED_PATHS) -> bool:
    path = urlparse(url).path or "/"
    for raw_p in allowed_prefixes:
        prefix = (raw_p or "").strip()
        if not prefix:
            continue
        if prefix == "/":
            return True
        clean_p = prefix.rstrip("/")
        if path == clean_p or path.startswith(clean_p + "/"):
            return True
    return False


def discover_urls_from_sitemap_and_rss(
    origin: str,
    *,
    seed_paths: tuple[str, ...] = DEFAULT_SEED_PATHS,
    extra_sitemaps: list[str] | None = None,
    is_allowed: Callable[[str], bool] | None = None,
    client: httpx.Client | None = None,
    resolver: Callable[[str], list[str]] | None = None,
    max_urls: int = 60,
) -> list[str]:
    """ค้นหาลิงก์ประกาศใหม่จาก Sitemap XML และ RSS/Atom Feed (ถ้าเว็บไซต์มีให้)"""
    base_host = urlparse(origin).netloc.lower()
    candidates = list(dict.fromkeys([
        *(extra_sitemaps or []),
        f"{origin}/sitemap.xml",
        f"{origin}/rss.xml",
        f"{origin}/feed",
    ]))
    found: list[str] = []
    seen_feeds: set[str] = set()

    own_client = client is None
    if own_client:
        client = httpx.Client(timeout=10.0, follow_redirects=True)

    def _parse_xml_feed(feed_url: str, depth: int = 0) -> None:
        if depth > 1 or feed_url in seen_feeds or len(found) >= max_urls:
            return
        seen_feeds.add(feed_url)
        try:
            validate_url_ssrf(feed_url, resolver=resolver)
            if is_allowed is not None and not is_allowed(feed_url):
                return
            resp = client.get(feed_url, follow_redirects=False)
            if resp.status_code != 200 or not resp.content:
                return
            ctype = (resp.headers.get("content-type") or "").lower()
            raw_txt = resp.text.lstrip()
            if "xml" not in ctype and not raw_txt.startswith("<?xml") and "<urlset" not in raw_txt[:400] and "<rss" not in raw_txt[:400]:
                return
            root = ET.fromstring(resp.content[: 2 * 1024 * 1024])
        except Exception:
            return

        tag_lower = root.tag.lower()
        # 1) Sitemap Index -> อ่าน Sitemap ย่อยต่อสูงสุด 3 ไฟล์
        if tag_lower.endswith("sitemapindex"):
            sub_locs = [el.text.strip() for el in root.findall(".//{*}loc") if el.text and el.text.strip()]
            for sub in sub_locs[:3]:
                if _same_site_host(urlparse(sub).netloc, base_host):
                    _parse_xml_feed(sub, depth + 1)
            return

        # 2) Urlset Sitemap หรือ RSS (<link>) / Atom (<link href="...">)
        raw_links: list[str] = []
        for loc_el in root.findall(".//{*}loc"):
            if loc_el.text and loc_el.text.strip():
                raw_links.append(loc_el.text.strip())
        for item_link in root.findall(".//item/link"):
            if item_link.text and item_link.text.strip():
                raw_links.append(item_link.text.strip())
        for atom_link in root.findall(".//{*}entry/{*}link"):
            href = (atom_link.attrib.get("href") or "").strip()
            if href:
                raw_links.append(href)

        for raw_u in raw_links:
            norm = normalize_url(origin, raw_u)
            if not norm or norm in found:
                continue
            if not _same_site_host(urlparse(norm).netloc, base_host):
                continue
            if not is_in_allowed_sections(norm, seed_paths):
                continue
            if is_allowed is not None and not is_allowed(norm):
                continue
            if is_detail_url(norm, seed_paths):
                found.append(norm)
                if len(found) >= max_urls:
                    break

    try:
        for cand in candidates:
            if len(found) >= max_urls:
                break
            _parse_xml_feed(cand, 0)
    finally:
        if own_client:
            client.close()

    return found


def _resolve_attachment_ext(final_url: str, filename_hint: str, content_type: str) -> tuple[str, str]:
    """คืนค่า (clean_filename, ext) ถ้านามสกุลอยู่ในรายการที่รองรับ มิฉะนั้นคืน ('', '')"""
    if content_type in _MIME_TO_EXT:
        ext = _MIME_TO_EXT[content_type]
    else:
        cand = filename_hint or os.path.basename(urlparse(final_url).path or "")
        ext = os.path.splitext(cand)[1].lower()
        if ext == ".doc":
            ext = ""
        elif ext == ".xls":
            ext = ""

    if ext not in SUPPORTED_ATTACHMENT_EXTS:
        return "", ""

    base = os.path.splitext(filename_hint or os.path.basename(urlparse(final_url).path or "") or "attachment")[0]
    base = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", base).strip(" ._")[:80] or "attachment"
    return f"{base}{ext}", ext


def crawl_site(
    base_url: str,
    *,
    seed_paths: tuple[str, ...] = DEFAULT_SEED_PATHS,
    is_allowed: Callable[[str], bool] | None = None,
    client: httpx.Client | None = None,
    resolver: Callable[[str], list[str]] | None = None,
    max_depth: int = 2,
    max_pages: int = 50,
    delay_seconds: float = 1.0,
    check_attachments: bool = True,
    download_attachments: bool = True,
    use_sitemap: bool = False,
    extra_sitemaps: list[str] | None = None,
    known_cache: dict[str, tuple[str, str]] | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> CrawlReport:
    """
    Deep Crawl แบบ 2-Stage + Incremental Cache:
    - เริ่มจาก seed_paths (และ Sitemap/RSS เมื่อเปิด use_sitemap=True)
    - ส่ง ETag / Last-Modified จาก known_cache เพื่อข้ามหน้าที่ไม่เปลี่ยนด้วย HTTP 304 ทันที
    - เก็บหน้าประกาศย่อยเข้า report.documents
    - ดาวน์โหลดไฟล์แนบ (.pdf, .docx, .xlsx, .pptx) ที่ไม่ติด robots.txt เข้า report.downloaded_attachments
      และบันทึกไฟล์ที่ติด robots.txt เข้า report.blocked_attachments
    """
    parsed_base = urlparse(base_url)
    origin = f"{parsed_base.scheme}://{parsed_base.netloc}"
    base_host = parsed_base.netloc.lower()
    cache_map = known_cache or {}

    queue: deque[tuple[str, int]] = deque()
    seen_pages: set[str] = set()
    seen_attachments: set[str] = set()

    for sp in seed_paths:
        u = origin + (sp if sp.startswith("/") else f"/{sp}")
        if u not in seen_pages:
            seen_pages.add(u)
            queue.append((u, 0))

    report = CrawlReport()

    if use_sitemap:
        feed_urls = discover_urls_from_sitemap_and_rss(
            origin,
            seed_paths=seed_paths,
            extra_sitemaps=extra_sitemaps,
            is_allowed=is_allowed,
            client=client,
            resolver=resolver,
            max_urls=max_pages,
        )
        for fu in feed_urls:
            if fu not in seen_pages:
                seen_pages.add(fu)
                queue.append((fu, 1))
                report.discovered_from_feeds += 1

    while queue and report.visited_pages < max_pages:
        url, depth = queue.popleft()

        if report.visited_pages > 0 and delay_seconds > 0:
            sleep_fn(delay_seconds)

        cached_etag, cached_lm = cache_map.get(url, ("", ""))
        # หน้าสารบัญ (depth 0) ไม่ส่ง 304 เพื่อให้อ่านลิงก์ประกาศมาใหม่ได้เสมอ
        use_etag = cached_etag if depth > 0 else ""
        use_lm = cached_lm if depth > 0 else ""

        try:
            res: FetchResult = fetch_page(
                url,
                is_allowed=is_allowed,
                client=client,
                resolver=resolver,
                etag=use_etag,
                last_modified=use_lm,
            )
            report.visited_pages += 1
        except BlockedByRobots as e:
            report.errors.append(str(e))
            continue
        except FetchError as e:
            report.errors.append(f"{url}: {e}")
            continue

        if res.not_modified:
            report.not_modified_pages += 1
            continue

        is_detail = is_detail_url(res.url, seed_paths)

        # 1) หน้าประกาศย่อยที่มีเนื้อหา -> เก็บเข้า documents
        if is_detail and res.text.strip():
            report.documents.append(
                CrawledDoc(
                    url=res.url,
                    title=res.title or res.url,
                    text=res.text,
                    section=_detect_section(res.url),
                    attachment_links=list(res.attachment_links),
                    etag=res.etag,
                    last_modified=res.last_modified,
                )
            )

        # 2) ตรวจสอบและดึงไฟล์แนบในหน้าประกาศย่อย
        if check_attachments and is_detail:
            for att_url in res.attachment_links:
                if att_url in seen_attachments:
                    continue
                seen_attachments.add(att_url)
                att_etag, att_lm = cache_map.get(att_url, ("", ""))
                try:
                    att_res = fetch_page(
                        att_url,
                        is_allowed=is_allowed,
                        client=client,
                        resolver=resolver,
                        etag=att_etag,
                        last_modified=att_lm,
                        max_bytes=MAX_ATTACHMENT_BYTES,
                    )
                    if att_res.not_modified:
                        report.not_modified_pages += 1
                        continue
                    if (
                        download_attachments
                        and att_res.raw_bytes
                        and len(report.downloaded_attachments) < MAX_ATTACHMENTS_PER_RUN
                    ):
                        fname, ext = _resolve_attachment_ext(
                            att_res.url,
                            att_res.filename_hint,
                            att_res.content_type,
                        )
                        if fname and ext:
                            report.downloaded_attachments.append(
                                CrawledAttachment(
                                    source_page=res.url,
                                    download_url=att_url,
                                    final_url=att_res.url,
                                    filename=fname,
                                    ext=ext,
                                    content=att_res.raw_bytes,
                                    etag=att_res.etag,
                                    last_modified=att_res.last_modified,
                                )
                            )
                except BlockedByRobots as e:
                    report.blocked_attachments.append(
                        BlockedAttachment(
                            source_page=res.url,
                            download_url=att_url,
                            blocked_url=e.url,
                        )
                    )
                except FetchError:
                    pass

        # 3) ไต่ลิงก์ถัดไปภายในโดเมนเดียวกัน (รองรับ Redirect www.) และหมวดที่อนุญาต ไม่เกิน max_depth
        if depth < max_depth:
            for link in res.links:
                if link in seen_pages:
                    continue
                if not _same_site_host(urlparse(link).netloc, base_host):
                    continue
                if not is_in_allowed_sections(link, seed_paths):
                    continue
                if depth >= 1 and not is_detail_url(link, seed_paths):
                    continue
                seen_pages.add(link)
                queue.append((link, depth + 1))

    return report
