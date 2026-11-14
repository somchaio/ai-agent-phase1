# Gemini 4 Argon tests/test_crawl_kb.py
# เพื่อทดสอบการเชื่อมทำงานตั้งแต่ run_crawl() -> บันทึกเอกสาร kind='url' ลง SQLite/Chroma -> ป้องกันเอกสารซ้ำ (unchanged) -> บันทึกรายการไฟล์ PDF ที่ติด robots.txt ลง app_meta:
from __future__ import annotations

import httpx
import pytest

from db import init_db
from knowledge import KnowledgeBase


class DummyEmbeddings:
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[0.1, 0.2, 0.3, 0.4] for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        return [0.1, 0.2, 0.3, 0.4]


def test_run_crawl_saves_url_docs_and_blocked_pdfs(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DB", str(tmp_path / "app.sqlite"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("KB_CHROMA_DIR", str(tmp_path / "chroma"))
    init_db()

    kb = KnowledgeBase()
    monkeypatch.setattr(kb, "_embedder", lambda: DummyEmbeddings())

    robots_txt = """
User-agent: *
Disallow: /
Allow: /news
"""
    html_list = """
    <html><head><title>ข่าว</title></head><body>
      <a href="/news/detail/501/data.html">ประกาศจัดซื้อ</a>
    </body></html>
    """
    html_detail = """
    <html><head><title>ประกาศเทศบาล เรื่อง สอบราคา</title></head><body>
      <article><p>รายละเอียดประกาศเทศบาลตำบลวิชิต เรื่อง สอบราคาซื้อวัสดุ</p></article>
      <a href="/news/download/?id=99&name=spec.pdf">ไฟล์แนบ</a>
    </body></html>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        p = request.url.path
        if p == "/robots.txt":
            return httpx.Response(200, text=robots_txt)
        if p == "/news":
            return httpx.Response(200, text=html_list, headers={"content-type": "text/html; charset=utf-8"})
        if p == "/news/detail/501/data.html":
            return httpx.Response(200, text=html_detail, headers={"content-type": "text/html; charset=utf-8"})
        if p == "/news/download/":
            return httpx.Response(302, headers={"Location": "/files/com_networknews/spec.pdf"})
        return httpx.Response(200, text="<html></html>", headers={"content-type": "text/html"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    summary = kb.run_crawl(
        owner_id=None,
        base_url="https://www.phuket-vichit.go.th",
        seed_paths=("/news",),
        client=client,
        resolver=lambda h: ["1.1.1.1"],
        delay_seconds=0,
    )
    kb.drain()

    assert summary["added"] == 1
    assert summary["blocked_count"] == 1

    docs = kb.list_documents()
    assert len(docs) == 1
    assert docs[0]["kind"] == "url"
    assert docs[0]["source_url"] == "https://www.phuket-vichit.go.th/news/detail/501/data.html"
    assert docs[0]["status"] == "ready"
    assert docs[0]["chunks"] >= 1

    state = kb.get_crawl_state()
    assert len(state["blocked_pdfs"]) == 1
    assert state["blocked_pdfs"][0]["blocked_url"].endswith("/files/com_networknews/spec.pdf")

    # รันซ้ำด้วยเนื้อหาเดิม ต้องได้ unchanged = 1 และไม่สร้างแถวซ้ำ
    client2 = httpx.Client(transport=httpx.MockTransport(handler))
    summary2 = kb.run_crawl(
        owner_id=None,
        base_url="https://www.phuket-vichit.go.th",
        seed_paths=("/news",),
        client=client2,
        resolver=lambda h: ["1.1.1.1"],
        delay_seconds=0,
    )
    assert summary2["unchanged"] == 1
    assert len(kb.list_documents()) == 1

    # ทดสอบบล็อกโดเมนที่ไม่อยู่ในรายการอนุญาต
    with pytest.raises(ValueError, match="ไม่อยู่ในรายการที่อนุญาต"):
        kb.run_crawl(owner_id=None, base_url="https://evil.example.com")

    kb.close()
