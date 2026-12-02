"""tests/test_round2_deep_crawler.py - ชุดทดสอบสำหรับรอบที่ 2:
1) Sitemap XML Discovery + 2-Stage Link Crawler
2) Attachment Auto-Ingestion (.docx) ผูก source_url กลับหน้าประกาศต้นทาง
3) Incremental Content-Hash & HTTP 304 ETag Sync ผ่านตาราง crawl_registry"""
from __future__ import annotations

import io
import httpx
from docx import Document as DocxDocument

from db import get_crawl_registry_entry, init_db
from knowledge import KnowledgeBase


class DummyEmbeddings:
    def __init__(self):
        self.calls = 0

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        return [[0.2, 0.3, 0.4, 0.5] for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        return [0.2, 0.3, 0.4, 0.5]


def _make_sample_docx_bytes(paragraph_text: str) -> bytes:
    doc = DocxDocument()
    doc.add_paragraph(paragraph_text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_deep_crawl_sitemap_attachments_and_incremental_sync(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DB", str(tmp_path / "app.sqlite"))
    monkeypatch.setenv("TABLES_DB", str(tmp_path / "tables.sqlite"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("KB_CHROMA_DIR", str(tmp_path / "chroma"))
    init_db()

    kb = KnowledgeBase()
    emb = DummyEmbeddings()
    monkeypatch.setattr(kb, "_embedder", lambda: emb)
    kb.set_crawl_domains(["agency.example.go.th"])

    docx_bytes = _make_sample_docx_bytes("รายละเอียดคุณลักษณะเฉพาะ TOR โครงการระบบคลาวด์ภาครัฐ")
    state_version = {"v": 1}

    robots_txt = """
User-agent: *
Allow: /announce
Allow: /downloads/
Disallow: /private/
Sitemap: https://agency.example.go.th/sitemap.xml
"""

    sitemap_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://agency.example.go.th/announce/2569/tor-cloud</loc></url>
      <url><loc>https://agency.example.go.th/private/secret</loc></url>
    </urlset>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.path
        if p == "/robots.txt":
            return httpx.Response(200, text=robots_txt)
        if p == "/sitemap.xml":
            return httpx.Response(200, text=sitemap_xml, headers={"content-type": "application/xml"})
        if p == "/announce":
            return httpx.Response(
                200,
                text="<html><body><h1>สารบัญประกาศ</h1></body></html>",
                headers={"content-type": "text/html; charset=utf-8"},
            )
        if p == "/announce/2569/tor-cloud":
            cur_etag = f'"v{state_version["v"]}"'
            if request.headers.get("if-none-match") == cur_etag:
                return httpx.Response(304, headers={"ETag": cur_etag})
            body_html = f"""
            <html><head><title>ประกาศร่าง TOR ครั้งที่ {state_version['v']}</title></head>
            <body><main>
              <p>ขอเชิญร่วมวิจารณ์ร่างขอบเขตของงาน รุ่นที่ {state_version['v']}</p>
              <table>
                <tr><th>รายการ</th><th>วงเงิน</th></tr>
                <tr><td>ระบบคลาวด์กลาง</td><td>{state_version['v']}000000</td></tr>
              </table>
              <a href="/downloads/tor_spec.docx">ดาวน์โหลดไฟล์แนบ TOR</a>
            </main></body></html>
            """
            return httpx.Response(
                200,
                text=body_html,
                headers={"content-type": "text/html; charset=utf-8", "ETag": cur_etag},
            )
        if p == "/downloads/tor_spec.docx":
            if request.headers.get("if-none-match") == '"att-v1"':
                return httpx.Response(304, headers={"ETag": '"att-v1"'})
            return httpx.Response(
                200,
                content=docx_bytes,
                headers={
                    "content-type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    "ETag": '"att-v1"',
                },
            )
        return httpx.Response(404)

    # รอบที่ 1: ดึงครั้งแรก -> ต้องเจอหน้าประกาศจาก Sitemap + ดาวน์โหลดไฟล์แนบ .docx สำเร็จ (รวม 2 เอกสาร)
    c1 = httpx.Client(transport=httpx.MockTransport(handler))
    sum1 = kb.run_crawl(
        owner_id=None,
        base_url="https://agency.example.go.th",
        seed_paths=("/announce",),
        use_sitemap=True,
        download_attachments=True,
        client=c1,
        resolver=lambda h: ["1.1.1.1"],
        delay_seconds=0,
    )
    kb.drain()

    assert sum1["discovered_from_feeds"] == 1
    assert sum1["attachments_ingested"] == 1
    assert sum1["added"] == 2

    docs = kb.list_documents()
    assert len(docs) == 2
    assert all(d["status"] == "ready" for d in docs)
    # ไฟล์แนบต้องผูก source_url กลับไปยังหน้าประกาศต้นทาง
    att_doc = next(d for d in docs if d["filename"].endswith(".docx"))
    assert att_doc["source_url"] == "https://agency.example.go.th/announce/2569/tor-cloud"

    reg_page = get_crawl_registry_entry("https://agency.example.go.th/announce/2569/tor-cloud")
    assert reg_page is not None and reg_page["etag"] == '"v1"'

    calls_after_run1 = emb.calls

    # รอบที่ 2: เนื้อหาไม่เปลี่ยน -> เซิร์ฟเวอร์ตอบ 304 Not Modified ต้องไม่เสียโควตาเรียก Embedding เลย
    c2 = httpx.Client(transport=httpx.MockTransport(handler))
    sum2 = kb.run_crawl(
        owner_id=None,
        base_url="https://agency.example.go.th",
        seed_paths=("/announce",),
        use_sitemap=True,
        download_attachments=True,
        client=c2,
        resolver=lambda h: ["1.1.1.1"],
        delay_seconds=0,
    )
    kb.drain()
    assert sum2["added"] == 0
    assert sum2["updated"] == 0
    assert sum2["unchanged"] >= 1
    assert emb.calls == calls_after_run1

    # รอบที่ 3: หน้าประกาศอัปเดตเนื้อหาเป็น v2 -> ต้องอัปเดตเฉพาะหน้าประกาศ ส่วนไฟล์แนบยังไม่เปลี่ยน
    state_version["v"] = 2
    c3 = httpx.Client(transport=httpx.MockTransport(handler))
    sum3 = kb.run_crawl(
        owner_id=None,
        base_url="https://agency.example.go.th",
        seed_paths=("/announce",),
        use_sitemap=True,
        download_attachments=True,
        client=c3,
        resolver=lambda h: ["1.1.1.1"],
        delay_seconds=0,
    )
    kb.drain()
    assert sum3["updated"] == 1
    assert len(kb.list_documents()) == 2
    assert emb.calls > calls_after_run1

    kb.close()
