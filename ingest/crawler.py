# Gemini 4 Argon ingest/crawler.py 
from __future__ import annotations

import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urlparse

import httpx

from ingest.web_fetch import (
    ATTACHMENT_URL_RE,
    DETAIL_URL_RE,
     BlockedByRobots,
    FetchError,
    FetchResult,
    fetch_page,
)

# 5 หมวดหมู่เริ่มต้นตามที่เลือก
DEFAULT_SEED_PATHS: tuple[str, ...] = (
    "/news",
    "/news_council",
    "/news_law",
    "/news_plan",
    "/news_plan_vichit",
)

# อนุญาตให้เดินตามเฉพาะหน้ารายการของ 5 หมวดนี้ หรือหน้าข่าว detail เท่านั้น
ALLOWED_SECTION_RE = re.compile(
    r"^/(news|news_council|news_law|news_plan|news_plan_vichit)(/|$|\?)"
)


@dataclass
class CrawledDoc:
    url: str
    title: str
    text: str
    section: str
    attachment_links: list[str] = field(default_factory=list)


@dataclass
class BlockedAttachment:
    source_page: str      # หน้าข่าวที่พบลิงก์นี้
    download_url: str     # ลิงก์ต้นทาง เช่น /news/download/?id=...
    blocked_url: str      # ปลายทางที่ติด robots.txt เช่น /files/com_networknews/...pdf


@dataclass
class CrawlReport:
    visited_pages: int = 0
    documents: list[CrawledDoc] = field(default_factory=list)
    blocked_attachments: list[BlockedAttachment] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _detect_section(url: str) -> str:
    path = urlparse(url).path or "/"
    parts = [p for p in path.split("/") if p]
    return parts[0] if parts else "news"


def is_detail_url(url: str) -> bool:
    path = urlparse(url).path or ""
    return bool(DETAIL_URL_RE.search(path))


def is_in_allowed_sections(url: str, allowed_prefixes: tuple[str, ...] = DEFAULT_SEED_PATHS) -> bool:
    path = urlparse(url).path or "/"
    for prefix in allowed_prefixes:
        if path == prefix or path.startswith(prefix + "/"):
            return True
    return False


def crawl_site(
    base_url: str,
    *,
    seed_paths: tuple[str, ...] = DEFAULT_SEED_PATHS,
    is_allowed: Callable[[str], bool] | None = None,
    client: httpx.Client | None = None,
    resolver: Callable[[str], list[str]] | None = None,
    max_depth: int = 2,
    max_pages: int = 80,
    delay_seconds: float = 1.0,
    check_attachments: bool = True,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> CrawlReport:
    """
    Crawl แบบตื้น (BFS):
    - เริ่มจาก seed_paths ทั้ง 5 หมวด
    - เก็บเฉพาะหน้า detail เข้า documents (แนวทาง A)
    - ตรวจสอบลิงก์ไฟล์แนบ ถ้า Redirect ไปติด robots.txt จะเก็บเข้า blocked_attachments (แนวทาง B)
    """
    parsed_base = urlparse(base_url)
    origin = f"{parsed_base.scheme}://{parsed_base.netloc}"
    base_host = parsed_base.netloc.lower()

    queue: deque[tuple[str, int]] = deque()
    seen_pages: set[str] = set()
    seen_attachments: set[str] = set()

    for sp in seed_paths:
        u = origin + (sp if sp.startswith("/") else f"/{sp}")
        if u not in seen_pages:
            seen_pages.add(u)
            queue.append((u, 0))

    report = CrawlReport()

    while queue and report.visited_pages < max_pages:
        url, depth = queue.popleft()

        if report.visited_pages > 0 and delay_seconds > 0:
            sleep_fn(delay_seconds)

        try:
            res: FetchResult = fetch_page(
                url,
                is_allowed=is_allowed,
                client=client,
                resolver=resolver,
            )
            report.visited_pages += 1
        except BlockedByRobots as e:
            report.errors.append(str(e))
            continue
        except FetchError as e:
            report.errors.append(f"{url}: {e}")
            continue

        # 1) ถ้าเป็นหน้าข่าว detail และมีเนื้อหา -> เก็บเข้า Knowledge (แนวทาง A)
        if is_detail_url(res.url) and res.text.strip():
            report.documents.append(
                CrawledDoc(
                    url=res.url,
                    title=res.title or res.url,
                    text=res.text,
                    section=_detect_section(res.url),
                    attachment_links=list(res.attachment_links),
                )
            )

        # 2) ตรวจสอบไฟล์แนบในหน้าข่าว (แนวทาง B)
        if check_attachments and is_detail_url(res.url):
            for att_url in res.attachment_links:
                if att_url in seen_attachments:
                    continue
                seen_attachments.add(att_url)
                try:
                    fetch_page(
                        att_url,
                        is_allowed=is_allowed,
                        client=client,
                        resolver=resolver,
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

        # 3) เดินตามลิงก์ถัดไป ถ้ายังไม่เกิน max_depth
        if depth < max_depth:
            for link in res.links:
                if link in seen_pages:
                    continue
                if urlparse(link).netloc.lower() != base_host:
                    continue
                if not is_in_allowed_sections(link, seed_paths):
                    continue
                # จากหน้ารายการ (depth 0) ให้เดินไปเฉพาะหน้า detail เพื่อไม่ให้หลุดไปหมวดอื่น
                if depth >= 1 and not is_detail_url(link):
                    continue
                seen_pages.add(link)
                queue.append((link, depth + 1))

    return report
