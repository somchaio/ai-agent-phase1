import io
import time

import pytest

import knowledge
from db import db, init_db
from knowledge import KnowledgeBase


class FakeEmb:
    def _vec(self, text):
        v = [0.0] * 64
        for ch in text:
            v[ord(ch) % 64] += 1.0
        n = sum(x * x for x in v) ** 0.5 or 1.0
        return [x / n for x in v]

    def embed_documents(self, texts):
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        return self._vec(text)


@pytest.fixture
def kb(monkeypatch, tmp_path):
    monkeypatch.setattr(knowledge, "get_embeddings", lambda *a, **k: FakeEmb())
    monkeypatch.setattr(knowledge, "embedding_id", lambda *a, **k: "fake:1")
    monkeypatch.setenv("APP_DB", str(tmp_path / "app.sqlite"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("KB_CHROMA_DIR", str(tmp_path / "chroma"))
    monkeypatch.setenv("KNOWLEDGE_FILE", str(tmp_path / "none.txt"))
    monkeypatch.setenv("TABLES_DB", str(tmp_path / "tables.sqlite"))
    monkeypatch.setenv("KB_MAX_DISTANCE", "2")


    init_db()
    k = KnowledgeBase()
    yield k
    k.close()


def add(kb, name, text):
    path, size, sha = kb.save_upload(io.BytesIO(text.encode()), ".txt", 10**6)
    return kb.add_file(owner_id=None, filename=name, stored_path=path, size=size, sha256=sha)


def test_ingest_search_and_delete(kb):
    a = add(kb, "leave.txt", "ลาพักร้อนได้ปีละ 10 วัน")
    add(kb, "room.txt", "ห้องประชุมชั้น 5 จองล่วงหน้า 1 วัน")
    kb.drain()
    assert {d["status"] for d in kb.list_documents()} == {"ready"}
    assert kb.invoke("ลาพักร้อน")[0].metadata["source"] == "leave.txt"
    assert kb.invoke("ห้องประชุม")[0].metadata["source"] == "room.txt"
    kb.delete_document(a)
    assert all(d.metadata["source"] != "leave.txt" for d in kb.invoke("ลาพักร้อน"))


def test_file_without_text_fails_with_reason(kb):
    doc_id = add(kb, "blank.txt", "   \n  ")
    kb.drain()
    doc = next(d for d in kb.list_documents() if d["id"] == doc_id)
    assert doc["status"] == "failed" and "ไม่พบข้อความ" in doc["error"]


def test_start_marks_interrupted_jobs_failed(kb):
    now = time.time()
    with db() as c:
        c.execute("INSERT INTO documents (id, filename, status, created_at, updated_at) "
                  "VALUES ('x', 'stuck.txt', 'processing', ?, ?)", (now, now))
    kb.start()
    assert kb.list_documents()[0]["status"] == "failed"


def test_legacy_knowledge_file_imported_once(kb, monkeypatch, tmp_path):
    legacy = tmp_path / "knowledge.txt"
    legacy.write_text("ห้องประชุมชั้น 5 จองล่วงหน้า 1 วัน", encoding="utf-8")
    monkeypatch.setenv("KNOWLEDGE_FILE", str(legacy))
    kb.start()
    kb.drain()
    kb.start()
    kb.drain()
    docs = kb.list_documents()
    assert [d["filename"] for d in docs] == ["knowledge.txt"] and docs[0]["status"] == "ready"

def add_bytes(kb, name, ext, data):
    path, size, sha = kb.save_upload(io.BytesIO(data), ext, 10**6)
    return kb.add_file(owner_id=None, filename=name, stored_path=path, size=size, sha256=sha)


def doc_of(kb, doc_id):
    return next(d for d in kb.list_documents() if d["id"] == doc_id)


def test_numeric_csv_goes_to_table_without_vectors(kb):
    doc_id = add_bytes(kb, "sales.csv", ".csv", "แผนก,ยอด\nขาย,1200\nขาย,800\nบัญชี,500\n".encode())
    kb.drain()
    d = doc_of(kb, doc_id)
    assert d["status"] == "ready" and d["chunks"] == 0 and "ตาราง" in d["note"]
    name = kb.tables.names_for(doc_id)[0]
    assert "2000" in kb.tables.query(f'SELECT SUM("ยอด") FROM "{name}" WHERE "แผนก" = \'ขาย\'')


def test_narrative_column_is_embedded_with_row_reference(kb):
    rows = "\n".join(f"ลูกค้า{i},{i * 100},ส่งของช้ามาก รอนานเกินไป ส่งของช้ามาก รอนานเกินไป ครั้งที่ {i}"
                     for i in range(1, 6))
    doc_id = add_bytes(kb, "c.csv", ".csv", ("ชื่อ,ยอด,ความคิดเห็น\n" + rows).encode())
    kb.drain()
    d = doc_of(kb, doc_id)
    assert d["status"] == "ready" and d["chunks"] == 5 and "ความคิดเห็น" in d["note"]
    hit = kb.invoke("ส่งของช้า")[0]
    assert "_row=" in hit.page_content and "ชื่อ: ลูกค้า" in hit.page_content
    name = kb.tables.names_for(doc_id)[0]
    kb.delete_document(doc_id)
    assert "no such table" in kb.tables.query(f'SELECT * FROM "{name}"')
    assert kb.invoke("ส่งของช้า") == []

def test_distance_threshold_filters_unrelated(kb, monkeypatch):
    add(kb, "leave.txt", "ลาพักร้อนได้ปีละ 10 วัน")
    kb.drain()
    monkeypatch.setenv("KB_MAX_DISTANCE", "0.05")
    assert kb.invoke("ลาพักร้อนได้ปีละ 10 วัน")[0].metadata["source"] == "leave.txt"
    assert kb.invoke("zzzz zzzz") == []

