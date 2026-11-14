# Gemini 4 Argon tests/test_web_fetch.py 
from __future__ import annotations

import httpx
import pytest

from ingest.crawler import DEFAULT_SEED_PATHS, crawl_site, is_detail_url, is_in_allowed_sections
from ingest.web_fetch import (
    BlockedByRobots,
    BlockedBySSRF,
    FetchError,
    extract_links,
    fetch_page,
    is_safe_ip,
    validate_url_ssrf,
)


def fake_public_resolver(host: str) -> list[str]:
    return ["1.1.1.1"]


# --- 1. ทดสอบการป้องกัน SSRF ---

@pytest.mark.parametrize(
    "ip,expected",
    [
        ("127.0.0.1", False),
        ("10.0.0.1", False),
        ("172.16.5.4", False),
        ("192.168.1.1", False),
        ("169.254.169.254", False),
        ("::1", False),
        ("8.8.8.8", True),
        ("1.1.1.1", True),
    ],
)
def test_is_safe_ip(ip: str, expected: bool):
    assert is_safe_ip(ip) is expected


def test_ssrf_blocks_localhost_and_private_ip():
    with pytest.raises(BlockedBySSRF):
        validate_url_ssrf("http://localhost/admin")
    with pytest.raises(BlockedBySSRF):
        validate_url_ssrf("http://127.0.0.1:8000/secret")
    with pytest.raises(BlockedBySSRF):
        validate_url_ssrf("http://169.254.169.254/latest/meta-data/")
    with pytest.raises(BlockedBySSRF):
        validate_url_ssrf("ftp://phuket-vichit.go.th/file.pdf", resolver=fake_public_resolver)


def test_ssrf_blocks_domain_resolving_to_private_ip():
    with pytest.raises(BlockedBySSRF):
        validate_url_ssrf(
            "https://internal.example.com/news",
            resolver=lambda h: ["192.168.10.25"],
        )


# --- 2. ทดสอบ Redirect + Robots (เคสจริงของ phuket-vichit.go.th) ---

def test_redirect_to_disallowed_files_is_blocked():
    """ลิงก์ /news/download/?id=1 ได้รับอนุญาต แต่พอ Redirect ไป /files/... ต้องถูกบล็อก"""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/news/download/":
            return httpx.Response(
                302,
                headers={"Location": "/files/com_networknews/2026-11_test.pdf"},
            )
        return httpx.Response(200, content=b"%PDF-1.4...", headers={"content-type": "application/pdf"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    # จำลองกฎ robots ของเทศบาล: อนุญาต /news แต่ไม่อนุญาต /files/
    is_allowed = lambda u: "/news" in u and "/files/" not in u

    with pytest.raises(BlockedByRobots) as exc_info:
        fetch_page(
            "https://www.phuket-vichit.go.th/news/download/?id=283359",
            is_allowed=is_allowed,
            client=client,
            resolver=fake_public_resolver,
        )

    assert "/files/com_networknews/2026-11_test.pdf" in exc_info.value.url
    assert "/news/download/" in (exc_info.value.redirected_from or "")


def test_redirect_to_internal_ip_is_blocked():
    """ถ้าเว็บภายนอก Redirect ไปยัง 127.0.0.1 ต้องถูกบล็อกทันที"""
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://127.0.0.1/admin"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(BlockedBySSRF):
        fetch_page(
            "https://www.phuket-vichit.go.th/news",
            client=client,
            resolver=fake_public_resolver,
        )


def test_too_many_redirects_raises_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "/news/loop"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(FetchError, match="Too many redirects"):
        fetch_page(
            "https://www.phuket-vichit.go.th/news",
            client=client,
            resolver=fake_public_resolver,
        )


# --- 3. ทดสอบการแยกหน้าข่าวและ Crawler A + B ---

def test_detail_and_allowed_section_matching():
    assert is_detail_url("https://www.phuket-vichit.go.th/news/detail/126381/data.html")
    assert is_detail_url("https://www.phuket-vichit.go.th/news_law/detail/99/data.html")
    assert not is_detail_url("https://www.phuket-vichit.go.th/news")

    assert is_in_allowed_sections("https://www.phuket-vichit.go.th/news_plan/detail/1/data.html")
    assert is_in_allowed_sections("https://www.phuket-vichit.go.th/news_plan_vichit")
    assert not is_in_allowed_sections("https://www.phuket-vichit.go.th/activityboss")


def test_crawl_collects_docs_and_records_blocked_pdf():
    pages = {
        "/news": """
            <html><head><title>ข่าวประชาสัมพันธ์</title></head><body>
              <a href="/news/detail/101/data.html">ประกาศที่ 1</a>
              <a href="/activityboss">กิจกรรมผู้บริหาร (นอกหมวด)</a>
            </body></html>
        """,
        "/news/detail/101/data.html": """
            <html><head><title>ประกาศเทศบาลตำบลวิชิต เรื่อง สอบราคา</title></head><body>
              <article><p>ประกาศเทศบาลตำบลวิชิต เรื่อง สอบราคาจ้างเหมา ลงวันที่ 10 พ.ย. 2569</p></article>
              <a href="/news/download/?id=555&name=doc.pdf">ดาวน์โหลด PDF</a>
            </body></html>
        """,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/news/download/":
            return httpx.Response(302, headers={"Location": "/files/com_networknews/doc.pdf"})
        if path in pages:
            return httpx.Response(200, text=pages[path], headers={"content-type": "text/html; charset=utf-8"})
        return httpx.Response(200, text="<html><body>empty</body></html>", headers={"content-type": "text/html"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    is_allowed = lambda u: "/files/" not in u

    report = crawl_site(
        "https://www.phuket-vichit.go.th",
        seed_paths=("/news", "/news_law"),
        is_allowed=is_allowed,
        client=client,
        resolver=fake_public_resolver,
        delay_seconds=0,
    )

    # แนวทาง A: เก็บเฉพาะหน้า detail (ไม่เอาหน้ารายการ /news เข้า Knowledge)
    assert len(report.documents) == 1
    doc = report.documents[0]
    assert doc.url == "https://www.phuket-vichit.go.th/news/detail/101/data.html"
    assert "ประกาศเทศบาลตำบลวิชิต" in doc.text
    assert doc.section == "news"

    # แนวทาง B: บันทึกลิงก์ PDF ที่ติด robots ตอน Redirect ไป /files/
    assert len(report.blocked_attachments) == 1
    blk = report.blocked_attachments[0]
    assert blk.source_page == doc.url
    assert "/news/download/" in blk.download_url
    assert blk.blocked_url.endswith("/files/com_networknews/doc.pdf")

def test_probe_domain_saves_robots_file_with_domain_name(tmp_path):
    from ingest.web_fetch import probe_domain

    robots_txt = "User-agent: *\nDisallow: /secret\nAllow: /news\n"
    page_html = """
    <html><head><title>ข่าวเทศบาล</title></head><body>
      <article><p>ประกาศรับสมัครงานเทศบาลตำบลตัวอย่างประจำปี 2569</p></article>
      <a href="/files/announce_01.pdf">เอกสารแนบ PDF</a>
      <a href="/news/detail/1/data.html">อ่านต่อ</a>
    </body></html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots_txt)
        return httpx.Response(200, text=page_html, headers={"content-type": "text/html; charset=utf-8"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    res = probe_domain(
        "https://www.example-city.go.th/news",
        save_dir=str(tmp_path),
        client=client,
        resolver=fake_public_resolver,
    )

    assert res["domain"] == "www.example-city.go.th"
    assert res["can_fetch_target"] is True
    assert "/news" in res["allow_rules"]
    assert "/secret" in res["disallow_rules"]
    assert res["attachment_count"] == 1
    assert res["pdf_links"] == ["https://www.example-city.go.th/files/announce_01.pdf"]

    saved_file = tmp_path / "www_example-city_go_th_robots.txt"
    assert saved_file.exists()
    assert "Allow: /news" in saved_file.read_text(encoding="utf-8")
