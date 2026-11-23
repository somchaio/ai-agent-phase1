"""rag_utils.py - ฟังก์ชันกลางสำหรับระบบ RAG (ใช้ chromadb และ langchain_core โดยตรง ไม่พึ่งพา langchain_community)"""
import hashlib
import logging
import os
import re
import sys
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

try:
    import readline  # noqa: F401  ทำให้ input() ลบ/แก้ภาษาไทยได้ทีละตัวอักษร
except ImportError:
    pass


def setup_console() -> None:
    """ตั้งให้อ่าน/เขียนเป็น UTF-8 และไม่ crash เมื่อเจอไบต์เสีย (แทนด้วย U+FFFD)"""
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def clean_input(text: str) -> str:
    """ลบอักขระแทนที่ (U+FFFD) ที่เกิดจากไบต์เสีย แล้วตัดช่องว่างหัวท้าย"""
    return text.replace("\ufffd", "").strip()


_DAYS = ["จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์", "อาทิตย์"]
_MONTHS = ["มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
           "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม"]


def today_text(tz: str = "Asia/Bangkok") -> str:
    """คืนวันเวลาปัจจุบันเป็นข้อความภาษาไทย เพื่อใส่ใน prompt"""
    now = datetime.now(ZoneInfo(tz))
    return (f"วัน{_DAYS[now.weekday()]}ที่ {now.day} {_MONTHS[now.month - 1]} "
            f"พ.ศ. {now.year + 543} (ค.ศ. {now.year}) เวลา {now:%H:%M} น.")


log = logging.getLogger("rag")
_LEGACY_INDEX = re.compile(r"^kb_[0-9a-f]{16}$")  # ชื่อ index รุ่นก่อนหน้า


def _prune_old_indexes(client, prefix: str, keep: str) -> None:
    """ลบ index เก่าของ 'ไฟล์เดียวกัน + embedding เดียวกัน' (และ index ชื่อรุ่นเก่า) เหลือเฉพาะตัวปัจจุบัน
    index ของ embedding หรือไฟล์อื่นจะไม่ถูกแตะ"""
    try:
        for c in client.list_collections():
            name = getattr(c, "name", c)  # chromadb บางรุ่นคืนชื่อ บางรุ่นคืน object
            if name != keep and (name.startswith(prefix) or _LEGACY_INDEX.match(name)):
                client.delete_collection(name)
    except Exception as e:  # ล้างไม่สำเร็จไม่ควรทำให้ระบบล้ม
        log.warning("ล้าง index เก่าไม่สำเร็จ: %s", e)


class _SimpleChromaRetriever:
    """Retriever ขนาดเบาที่ทำงานคู่กับ chromadb client โดยตรง คืนค่า list[Document] เหมือน LangChain Retriever"""

    def __init__(self, collection, embeddings, k: int = 2, client=None):
        self._col = collection
        self._collection = collection
        self._emb = embeddings
        self.k = k
        self._client = client
        self.vectorstore = self  # รองรับ tests/test_core.py ที่เรียก retriever.vectorstore._client

    def invoke(self, query: str, config=None, **kwargs) -> list[Document]:
        total = self._col.count()
        if total == 0:
            return []
        q_vec = self._emb.embed_query(query)
        res = self._col.query(
            query_embeddings=[q_vec],
            n_results=min(self.k, total),
            include=["documents", "metadatas"],
        )
        docs = res.get("documents", [[]])[0]
        metas = res.get("metadatas", [[]])[0]
        return [Document(page_content=d, metadata=m or {}) for d, m in zip(docs, metas)]



def build_retriever(file_path: str, embeddings, chunk_size: int = 500,
                    chunk_overlap: int = 50, k: int = 2,
                    persist_dir: str | None = None, index_tag: str = ""):
    """โหลดไฟล์ -> ตัดข้อความ -> เวกเตอร์ใน Chroma -> คืน retriever
    ถ้าระบุ persist_dir จะเก็บลงดิสก์ ทำ embedding ใหม่เฉพาะเมื่อไฟล์/โมเดล/พารามิเตอร์เปลี่ยน
    และลบ index เก่าที่ไม่ใช้แล้วให้อัตโนมัติ"""
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"ไม่พบไฟล์เอกสาร: {file_path}")

    import chromadb
    from chromadb.config import Settings

    def load_splits() -> list[Document]:
        with open(file_path, "r", encoding="utf-8") as f:
            raw_text = f.read()
        base_doc = Document(page_content=raw_text, metadata={"source": file_path})
        return RecursiveCharacterTextSplitter(
            chunk_size=chunk_size, chunk_overlap=chunk_overlap
        ).split_documents([base_doc])

    def add_splits_to_collection(col, splits: list[Document]) -> None:
        if not splits:
            return
        texts = [d.page_content for d in splits]
        vecs = embeddings.embed_documents(texts)
        metas = [dict(d.metadata or {"source": file_path}) for d in splits]
        ids = [f"chunk_{i}" for i in range(len(splits))]
        col.add(ids=ids, documents=texts, embeddings=vecs, metadatas=metas)

    if not persist_dir:
        client = chromadb.EphemeralClient(settings=Settings(anonymized_telemetry=False))
        col = client.get_or_create_collection(name=f"mem_{uuid.uuid4().hex[:12]}")
        add_splits_to_collection(col, load_splits())
        return _SimpleChromaRetriever(col, embeddings, k=k, client=client)

    with open(file_path, "rb") as f:
        content_digest = hashlib.sha256(f.read()).hexdigest()[:16]
    scope = hashlib.sha256(
        f"{os.path.abspath(file_path)}|{index_tag}|{chunk_size}|{chunk_overlap}".encode()
    ).hexdigest()[:8]
    prefix = f"kb_{scope}_"             # prefix เดียวกัน = ไฟล์เดียวกัน + embedding เดียวกัน
    name = f"{prefix}{content_digest}"  # เนื้อหาเปลี่ยน -> ชื่อเปลี่ยน -> สร้าง index ใหม่

    os.makedirs(persist_dir, exist_ok=True)
    client = chromadb.PersistentClient(path=persist_dir, settings=Settings(anonymized_telemetry=False))
    col = client.get_or_create_collection(name=name)
    if col.count() == 0:  # ยังไม่เคยทำ index ชุดนี้
        add_splits_to_collection(col, load_splits())
    _prune_old_indexes(client, prefix, keep=name)
    return _SimpleChromaRetriever(col, embeddings, k=k, client=client)


def format_docs(docs) -> str:
    parts = []
    for doc in docs:
        src = (getattr(doc, "metadata", None) or {}).get("source")
        parts.append(f"[แหล่งที่มา: {src}]\n{doc.page_content}" if src else doc.page_content)
    return "\n\n".join(parts)
