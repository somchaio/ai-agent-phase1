"""knowledge.py - ฐานความรู้หลายเอกสาร
ไฟล์ต้นฉบับ: data/uploads | เวกเตอร์: Chroma | ทะเบียนและสถานะ: ตาราง documents ใน app.sqlite
ใช้เป็น retriever ของ Agent ได้โดยตรง (มีเมธอด invoke)"""
import hashlib
import json
import logging
import os
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

import re
from db import (
    db,
    delete_doc_from_fts,
    ensure_phase2_columns,
    ensure_seeded_api_connections,
    get_api_connection,
    index_chunks_to_fts,
    list_api_connections,
    normalize_broken_thai_pdf_text,
    upsert_api_connection,
)
from extract import TABLE_EXTS, ExtractError, extract_tables, extract_text, sniff
from providers import embedding_id, get_embeddings, get_env
from tables import TableStore

log = logging.getLogger("agent-api")


class UploadTooLarge(Exception):
    pass


def clean_filename(name: str | None) -> str:
    """ชื่อไฟล์ที่ผู้ใช้ส่งมาใช้แสดงผลเท่านั้น ไฟล์ที่เก็บจริงตั้งชื่อเองด้วยรหัสสุ่ม"""
    name = os.path.basename((name or "").replace("\\", "/"))
    name = "".join(ch for ch in name if ch.isprintable()).strip()
    stem, ext = os.path.splitext(name)
    if len(name) > 120:
        name = stem[: max(1, 120 - len(ext))] + ext
    return name or "unnamed"


def _max_distance() -> float:
    try:
        return float(get_env("KB_MAX_DISTANCE", "0.67") or 0.67)
    except ValueError:
        return 0.67


class KnowledgeBase:
    def __init__(self, chunk_size: int = 500, chunk_overlap: int = 50, k: int = 4):
        self.chunk_size, self.chunk_overlap, self.k = chunk_size, chunk_overlap, k
        self.upload_dir = get_env("UPLOAD_DIR", "./data/uploads")
        self.chroma_dir = get_env("KB_CHROMA_DIR", "./data/chroma_kb")
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="kb-ingest")
        self._lock = threading.Lock()
        self._client = self._col = self._emb = None
        self._tag = ""
        self._progress: dict[str, dict] = {}
        self.tables = TableStore()

    # ---------- เปิดของหนักเมื่อใช้จริงครั้งแรก ----------
    def _open(self):
        with self._lock:
            if self._col is None:
                import chromadb
                from chromadb.config import Settings
                os.makedirs(self.chroma_dir, exist_ok=True)
                self._tag = embedding_id()
                self._client = chromadb.PersistentClient(
                    path=self.chroma_dir, settings=Settings(anonymized_telemetry=False))
                key = f"{self._tag}|{self.chunk_size}|{self.chunk_overlap}"
                name = "kb_" + hashlib.sha256(key.encode()).hexdigest()[:12]
                self._col = self._client.get_or_create_collection(
                    name=name, metadata={"hnsw:space": "cosine"})
            return self._col

    def _embedder(self):
        with self._lock:
            if self._emb is None:
                self._emb = get_embeddings()
            return self._emb

    # ---------- ค้นหา (Agent เรียกผ่าน Tool search_knowledge) ----------
    def invoke(self, query: str, config=None, **kwargs) -> list[Document]:
        col = self._open()
        total = col.count()
        if total == 0:
            return []
        res = col.query(query_embeddings=[self._embedder().embed_query(query)],
                        n_results=min(self.k, total), include=["documents", "metadatas", "distances"])
        limit = _max_distance()
        return [Document(page_content=d, metadata=m or {})
                for d, m, dist in zip(res["documents"][0], res["metadatas"][0], res["distances"][0])
                if dist <= limit]

    # ---------- รับไฟล์ ----------
    def save_upload(self, fileobj, ext: str, max_bytes: int) -> tuple[str, int, str]:
        """เขียนไฟล์ลงดิสก์ทีละส่วน ตัดทันทีเมื่อเกินขนาด คืน (path, ขนาด, sha256)"""
        os.makedirs(self.upload_dir, mode=0o700, exist_ok=True)
        path = os.path.join(self.upload_dir, uuid.uuid4().hex + ext)
        digest, size, first = hashlib.sha256(), 0, True
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as out:
                while True:
                    chunk = fileobj.read(1024 * 1024)
                    if not chunk:
                        break
                    if first:
                        sniff(ext, chunk[:1024])
                        first = False
                    size += len(chunk)
                    if size > max_bytes:
                        raise UploadTooLarge()
                    digest.update(chunk)
                    out.write(chunk)
            if size == 0:
                raise ExtractError("ไฟล์ว่าง")
        except Exception:
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
            raise
        return path, size, digest.hexdigest()

    def add_file(self, *, owner_id, filename: str, stored_path: str, size: int, sha256: str) -> str:
        doc_id, now = uuid.uuid4().hex, time.time()
        with db() as c:
            c.execute(
                "INSERT INTO documents (id, owner_id, filename, kind, stored_path, size_bytes, sha256, "
                "status, created_at, updated_at) VALUES (?, ?, ?, 'file', ?, ?, ?, 'processing', ?, ?)",
                (doc_id, owner_id, filename, stored_path, size, sha256, now, now))
        self._executor.submit(self._ingest, doc_id)
        return doc_id

    # ---------- ทะเบียนเอกสาร (รวม embedding_model และ source_url) ----------
    def list_documents(self) -> list[dict]:
        ensure_phase2_columns()
        current_emb = self._tag or embedding_id()
        with db() as c:
            rows = c.execute(
                "SELECT d.id, d.filename, d.kind, d.source_url, d.status, d.error, d.note, "
                "d.chunks, d.pages, d.ocr_pages, d.size_bytes, d.created_at, d.owner_id, "
                "COALESCE(d.embedding_model, ?) AS embedding_model, "
                "COALESCE(d.ocr_model, '') AS ocr_model, "
                "COALESCE(d.ocr_ms, 0) AS ocr_ms, "
                "COALESCE(d.embed_ms, 0) AS embed_ms, "
                "COALESCE(d.total_ms, 0) AS total_ms, "
                "u.username AS owner "
                "FROM documents d LEFT JOIN users u ON u.id = d.owner_id "
                "ORDER BY d.created_at DESC",
                (current_emb,),
            ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            if item["status"] == "processing":
                item["progress"] = self._progress.get(
                    item["id"],
                    {"percent": 5, "label": "รอคิวประมวลผล...", "stage": "queued"},
                )
            out.append(item)
        return out

    def get_document(self, doc_id: str) -> dict | None:
        ensure_phase2_columns()
        with db() as c:
            row = c.execute(
                "SELECT id, owner_id, filename, kind, source_url, status, stored_path, "
                "pages, ocr_pages, chunks, COALESCE(ocr_model, '') AS ocr_model, "
                "COALESCE(embedding_model, '') AS embedding_model "
                "FROM documents WHERE id = ?",
                (doc_id,),
            ).fetchone()
        return dict(row) if row else None

    def inspect_document_chunks(self, doc_id: str) -> dict | None:
        """ดึงชิ้นข้อความ (Chunks) และโครงสร้าง/ตัวอย่างแถวของตาราง SQL (สำหรับไฟล์ CSV/Excel) มาตรวจสอบคุณภาพข้อมูล"""
        import sqlite3
        from collections import Counter

        doc = self.get_document(doc_id)
        if not doc:
            return None

        chunks_out: list[dict] = []
        with db() as c:
            try:
                rows = c.execute(
                    "SELECT chunk_id, page, content FROM kb_chunks_fts WHERE doc_id = ?",
                    (doc_id,),
                ).fetchall()
                for r in rows:
                    cid = r["chunk_id"]
                    idx_num = int(cid.split(":")[-1]) if ":" in cid and cid.split(":")[-1].isdigit() else len(chunks_out)
                    norm_txt = normalize_broken_thai_pdf_text(r["content"] or "")
                    chunks_out.append(
                        {
                            "index": idx_num + 1,
                            "chunk_id": cid,
                            "page": r["page"] or "",
                            "text": norm_txt,
                            "chars": len(norm_txt),
                        }
                    )
            except Exception:
                pass

        if not chunks_out:
            try:
                res = self._open().get(where={"doc_id": doc_id}, include=["documents", "metadatas"])
                for cid, txt, meta in zip(res.get("ids") or [], res.get("documents") or [], res.get("metadatas") or []):
                    m = meta or {}
                    idx_num = int(cid.split(":")[-1]) if ":" in cid and cid.split(":")[-1].isdigit() else len(chunks_out)
                    norm_txt = normalize_broken_thai_pdf_text(txt or "")
                    chunks_out.append(
                        {
                            "index": idx_num + 1,
                            "chunk_id": cid,
                            "page": str(m.get("page") or m.get("source") or ""),
                            "text": norm_txt,
                            "chars": len(norm_txt),
                        }
                    )
            except Exception:
                pass

        chunks_out.sort(key=lambda x: x["index"])

        # --- ตรวจสอบตาราง SQL ใน tables.sqlite (สำหรับไฟล์ .csv / .xlsx ที่เก็บข้อมูลเป็นตาราง SQL) ---
        sql_cards: list[dict] = []
        has_sql_table = False
        try:
            all_tbl_meta = self.tables.list_tables_meta() if getattr(self, "tables", None) else []
            doc_tbls = [
                t for t in all_tbl_meta
                if t.get("doc_id") == doc_id
                or str(t.get("table_name") or t.get("name") or "").startswith(f"t_{doc_id[:10]}_")
            ]
            if doc_tbls:
                has_sql_table = True
                tbl_db_path = (
                    getattr(self.tables, "db_path", None)
                    or getattr(self.tables, "path", None)
                    or getattr(self.tables, "_path", None)
                    or get_env("TABLES_DB_PATH", "./data/tables.sqlite")
                )
                try:
                    from db import get_table_column_descriptions
                    all_col_descs = get_table_column_descriptions()
                except Exception:
                    all_col_descs = {}

                if tbl_db_path and os.path.isfile(tbl_db_path):
                    tconn = sqlite3.connect(tbl_db_path)
                    try:
                        for t_meta in doc_tbls:
                            tname = t_meta.get("table_name") or t_meta.get("name") or ""
                            if not tname:
                                continue
                            total_rows = tconn.execute(f'SELECT COUNT(*) FROM "{tname}"').fetchone()[0]
                            cur = tconn.execute(f'SELECT * FROM "{tname}" LIMIT 100')
                            raw_cols = [d[0] for d in (cur.description or [])]
                            sample_rows = cur.fetchall()

                            vis_indices = [i for i, cn in enumerate(raw_cols) if not cn.startswith("_")]
                            vis_cols = [raw_cols[i] for i in vis_indices]
                            d_map = all_col_descs.get(tname) or {}

                            schema_lines = [
                                f"📊 ตาราง SQL: {tname} · จำนวนข้อมูลทั้งหมด {total_rows:,} แถว · {len(vis_cols)} คอลัมน์",
                                "รายชื่อคอลัมน์และตัวอย่างค่าในตาราง:",
                            ]
                            for ci in vis_indices:
                                cname = raw_cols[ci]
                                vals = [
                                    str(r[ci]).strip()
                                    for r in sample_rows
                                    if r[ci] is not None and str(r[ci]).strip() != ""
                                ]
                                top_v = ", ".join(v[:30] for v, _ in Counter(vals).most_common(4)) if vals else "(ว่าง)"
                                desc_note = f" [คำอธิบาย: {d_map[cname]}]" if cname in d_map else ""
                                schema_lines.append(f"  • {cname}{desc_note} -> ตัวอย่าง: {top_v}")

                            schema_txt = "\n".join(schema_lines)
                            sql_cards.append(
                                {
                                    "index": len(sql_cards) + 1,
                                    "chunk_id": f"{tname}:schema",
                                    "page": f"โครงสร้างตาราง {tname}",
                                    "text": schema_txt,
                                    "chars": len(schema_txt),
                                }
                            )

                            # หากไม่มี Vector Chunks (เช่น .csv ล้วน) ให้แสดงตัวอย่างแถวข้อมูลจริง 100 แถวแรกแบ่งชุดละ 20 แถว
                            if not chunks_out and sample_rows:
                                for start_r in range(0, len(sample_rows), 20):
                                    batch_r = sample_rows[start_r : start_r + 20]
                                    end_r = start_r + len(batch_r)
                                    row_lines = []
                                    for offset_r, r_tup in enumerate(batch_r, start=start_r + 1):
                                        pairs = [
                                            f"{raw_cols[ci]}={r_tup[ci]}"
                                            for ci in vis_indices
                                            if r_tup[ci] is not None and str(r_tup[ci]).strip() != ""
                                        ]
                                        row_lines.append(f"[แถว {offset_r}] " + " | ".join(pairs))
                                    block_txt = "\n".join(row_lines)
                                    sql_cards.append(
                                        {
                                            "index": len(sql_cards) + 1,
                                            "chunk_id": f"{tname}:rows_{start_r + 1}_{end_r}",
                                            "page": f"ตัวอย่างแถวที่ {start_r + 1}–{end_r} (จาก {total_rows:,})",
                                            "text": block_txt,
                                            "chars": len(block_txt),
                                        }
                                    )
                    finally:
                        tconn.close()
        except Exception:
            pass

        if sql_cards:
            if chunks_out:
                offset = len(sql_cards)
                for ch in chunks_out:
                    ch["index"] += offset
            chunks_out = sql_cards + chunks_out

        total_chars = sum(ch["chars"] for ch in chunks_out)
        avg_chars = int(total_chars / len(chunks_out)) if chunks_out else 0
        weird_chars = 0
        tiny_chunks = 0
        for ch in chunks_out:
            t = ch["text"]
            if ch["chars"] < 35:
                tiny_chunks += 1
            weird_chars += t.count("\ufffd") + len(re.findall(r"[^\w\s\u0E00-\u0E7F.,:;!?()\[\]{}\"'/\-+*=%฿$&@#<>|•·–]", t))

        noise_ratio = round((weird_chars / max(1, total_chars)) * 100, 2)
        warnings: list[str] = []
        if not chunks_out and not has_sql_table and doc["status"] == "ready":
            warnings.append("ไม่พบชิ้นข้อความในดัชนีค้นหา แนะนำให้กด Rebuild หรืออัปโหลดใหม่")
        if not has_sql_table and doc["pages"] > 0 and total_chars / max(1, doc["pages"]) < 60:
            warnings.append("ปริมาณตัวอักษรเฉลี่ยต่อหน้าน้อยมาก (ภาพสแกนอาจเบลอ มืด หรือเป็นรูปกราฟส่วนใหญ่)")
        if noise_ratio > 3.5:
            warnings.append(f"พบอักขระพิเศษ/สัญลักษณ์แปลกปลอมค่อนข้างสูง ({noise_ratio}%) ควรตรวจเช็กข้อความด้านล่าง")
        if not has_sql_table and tiny_chunks > max(3, len(chunks_out) // 2):
            warnings.append(f"พบชิ้นข้อความสั้นผิดปกติ ({tiny_chunks} ชิ้น) อาจเกิดจากหัวกระดาษ/ท้ายกระดาษแยกตัว")

        return {
            "document": {
                "id": doc["id"],
                "filename": doc["filename"],
                "kind": doc["kind"],
                "source_url": doc["source_url"],
                "pages": doc["pages"],
                "ocr_pages": doc["ocr_pages"],
                "chunks_count": len(chunks_out),
                "ocr_model": doc["ocr_model"],
                "embedding_model": doc["embedding_model"],
                "has_file": bool(doc["stored_path"] and os.path.isfile(doc["stored_path"])),
            },
            "quality": {
                "total_chars": total_chars,
                "avg_chunk_chars": avg_chars,
                "noise_percent": noise_ratio,
                "tiny_chunks": tiny_chunks,
                "status": "warn" if warnings else "good",
                "warnings": warnings,
            },
            "chunks": chunks_out,
        }


    def count(self) -> int:
        with db() as c:
            return c.execute("SELECT COUNT(*) FROM documents").fetchone()[0]

    def find_duplicate(self, sha256: str) -> str | None:
        with db() as c:
            row = c.execute("SELECT filename FROM documents WHERE sha256 = ? AND status != 'failed' LIMIT 1",
                            (sha256,)).fetchone()
        return row["filename"] if row else None

    def delete_document(self, doc_id: str) -> None:
        doc = self.get_document(doc_id)
        if not doc:
            return
        self._open().delete(where={"doc_id": doc_id})
        self.tables.drop_doc(doc_id)
        delete_doc_from_fts(doc_id)

        with db() as c:
            for cleanup_sql in (
                "DELETE FROM google_sheet_sources WHERE doc_id = ?",
                "DELETE FROM crawl_registry WHERE doc_id = ?",
            ):
                try:
                    c.execute(cleanup_sql, (doc_id,))
                except Exception:
                    pass
            c.execute("DELETE FROM documents WHERE id = ?", (doc_id,))

        if doc["stored_path"]:
            try:
                os.remove(doc["stored_path"])
            except FileNotFoundError:
                pass

    # ---------- นำเข้าจากเว็บ / Deep Crawl & Incremental Vector Sync ----------
    def upsert_url_document(
        self,
        *,
        owner_id: int | None,
        url: str,
        title: str,
        text: str,
        section: str = "news",
        etag: str = "",
        last_modified: str = "",
    ) -> tuple[str, str]:
        from db import upsert_crawl_registry

        full_text = f"หัวข้อ: {title}\nหมวดหมู่: {section}\nแหล่งที่มา: {url}\n\n{text.strip()}\n"
        raw = full_text.encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        size = len(raw)

        with db() as c:
            existing = c.execute(
                "SELECT id, sha256, stored_path, status FROM documents WHERE kind = 'url' AND source_url = ?",
                (url,),
            ).fetchone()

        if existing and existing["sha256"] == digest and existing["status"] == "ready":
            upsert_crawl_registry(
                url,
                doc_id=existing["id"],
                content_sha256=digest,
                etag=etag,
                last_modified=last_modified,
                kind="page",
                source_page=url,
            )
            return existing["id"], "unchanged"

        os.makedirs(self.upload_dir, mode=0o700, exist_ok=True)
        path = os.path.join(self.upload_dir, uuid.uuid4().hex + ".txt")
        with open(path, "wb") as f:
            f.write(raw)
        os.chmod(path, 0o600)

        clean_title = clean_filename(title or url)
        if not clean_title.endswith(".txt"):
            clean_title = clean_title[:116] + ".txt"
        note = f"หมวด: {section}"
        now = time.time()

        if existing:
            doc_id = existing["id"]
            old_path = existing["stored_path"]
            try:
                self._open().delete(where={"doc_id": doc_id})
                delete_doc_from_fts(doc_id)
            except Exception:
                pass
            with db() as c:
                c.execute(
                    "UPDATE documents SET owner_id = ?, filename = ?, stored_path = ?, "
                    "size_bytes = ?, sha256 = ?, status = 'processing', error = NULL, "
                    "note = ?, chunks = 0, updated_at = ? WHERE id = ?",
                    (owner_id, clean_title, path, size, digest, note, now, doc_id),
                )
            if old_path and old_path != path:
                try:
                    os.remove(old_path)
                except FileNotFoundError:
                    pass
            upsert_crawl_registry(
                url,
                doc_id=doc_id,
                content_sha256=digest,
                etag=etag,
                last_modified=last_modified,
                kind="page",
                source_page=url,
            )
            self._executor.submit(self._ingest, doc_id)
            return doc_id, "updated"

        doc_id = uuid.uuid4().hex
        with db() as c:
            c.execute(
                "INSERT INTO documents (id, owner_id, filename, kind, source_url, stored_path, "
                "size_bytes, sha256, status, note, created_at, updated_at) "
                "VALUES (?, ?, ?, 'url', ?, ?, ?, ?, 'processing', ?, ?, ?)",
                (doc_id, owner_id, clean_title, url, path, size, digest, note, now, now),
            )
        upsert_crawl_registry(
            url,
            doc_id=doc_id,
            content_sha256=digest,
            etag=etag,
            last_modified=last_modified,
            kind="page",
            source_page=url,
        )
        self._executor.submit(self._ingest, doc_id)
        return doc_id, "added"

    def upsert_crawled_attachment(
        self,
        *,
        owner_id: int | None,
        download_url: str,
        source_page: str,
        filename: str,
        ext: str,
        content: bytes,
        etag: str = "",
        last_modified: str = "",
    ) -> tuple[str | None, str]:
        """บันทึกไฟล์แนบ (.pdf, .docx, .xlsx, .pptx) จากหน้าประกาศเข้าคลังเวกเตอร์/OCR/SQL อัตโนมัติ
        พร้อมตรวจ SHA256 ไม่ทำ OCR ซ้ำถ้าไฟล์ไม่เปลี่ยน และผูก source_url กลับไปยังหน้าประกาศต้นทาง"""
        from db import get_crawl_registry_entry, upsert_crawl_registry

        if not content:
            return None, "skipped"
        try:
            sniff(ext, content[:1024])
        except ExtractError:
            return None, "skipped"

        digest = hashlib.sha256(content).hexdigest()
        size = len(content)
        reg = get_crawl_registry_entry(download_url)

        existing = None
        with db() as c:
            if reg and reg.get("doc_id"):
                existing = c.execute(
                    "SELECT id, sha256, stored_path, status FROM documents WHERE id = ?",
                    (reg["doc_id"],),
                ).fetchone()
            if not existing:
                existing = c.execute(
                    "SELECT id, sha256, stored_path, status FROM documents WHERE sha256 = ? AND status != 'failed' LIMIT 1",
                    (digest,),
                ).fetchone()

        if existing and existing["sha256"] == digest and existing["status"] == "ready":
            upsert_crawl_registry(
                download_url,
                doc_id=existing["id"],
                content_sha256=digest,
                etag=etag,
                last_modified=last_modified,
                kind="attachment",
                source_page=source_page,
            )
            return existing["id"], "unchanged"

        os.makedirs(self.upload_dir, mode=0o700, exist_ok=True)
        path = os.path.join(self.upload_dir, uuid.uuid4().hex + ext)
        with open(path, "wb") as f:
            f.write(content)
        os.chmod(path, 0o600)

        disp_name = clean_filename(filename)
        if not disp_name.lower().endswith(ext):
            disp_name = disp_name[: 120 - len(ext)] + ext
        note = f"ไฟล์แนบประกาศ ({ext.lstrip('.').upper()})"
        now = time.time()

        if existing and reg and reg.get("doc_id") == existing["id"]:
            doc_id = existing["id"]
            old_path = existing["stored_path"]
            try:
                self._open().delete(where={"doc_id": doc_id})
                self.tables.drop_doc(doc_id)
                delete_doc_from_fts(doc_id)
            except Exception:
                pass
            with db() as c:
                c.execute(
                    "UPDATE documents SET owner_id = ?, filename = ?, source_url = ?, stored_path = ?, "
                    "size_bytes = ?, sha256 = ?, status = 'processing', error = NULL, note = ?, chunks = 0, updated_at = ? "
                    "WHERE id = ?",
                    (owner_id, disp_name, source_page, path, size, digest, note, now, doc_id),
                )
            if old_path and old_path != path:
                try:
                    os.remove(old_path)
                except FileNotFoundError:
                    pass
            upsert_crawl_registry(
                download_url,
                doc_id=doc_id,
                content_sha256=digest,
                etag=etag,
                last_modified=last_modified,
                kind="attachment",
                source_page=source_page,
            )
            self._executor.submit(self._ingest, doc_id)
            return doc_id, "updated"

        doc_id = uuid.uuid4().hex
        with db() as c:
            c.execute(
                "INSERT INTO documents (id, owner_id, filename, kind, source_url, stored_path, "
                "size_bytes, sha256, status, note, created_at, updated_at) "
                "VALUES (?, ?, ?, 'url', ?, ?, ?, ?, 'processing', ?, ?, ?)",
                (doc_id, owner_id, disp_name, source_page, path, size, digest, note, now, now),
            )
        upsert_crawl_registry(
            download_url,
            doc_id=doc_id,
            content_sha256=digest,
            etag=etag,
            last_modified=last_modified,
            kind="attachment",
            source_page=source_page,
        )
        self._executor.submit(self._ingest, doc_id)
        return doc_id, "added"

    def get_crawl_state(self) -> dict:
        default_domains = ["www.phuket-vichit.go.th"]
        with db() as c:
            rows = dict(
                c.execute(
                    "SELECT key, value FROM app_meta WHERE key IN ('crawl_domains', 'crawl_status', 'crawl_blocked_pdfs', 'crawl_options')"
                ).fetchall()
            )
        domains = json.loads(rows["crawl_domains"]) if "crawl_domains" in rows else default_domains
        status = json.loads(rows["crawl_status"]) if "crawl_status" in rows else {"state": "idle"}
        blocked = json.loads(rows["crawl_blocked_pdfs"]) if "crawl_blocked_pdfs" in rows else []
        opts = json.loads(rows["crawl_options"]) if "crawl_options" in rows else {}
        return {"domains": domains, "status": status, "blocked_pdfs": blocked, "options": opts}

    def set_crawl_domains(self, domains: list[str]) -> list[str]:
        cleaned = []
        for d in domains:
            d = d.strip().lower()
            if d.startswith(("http://", "https://")):
                from urllib.parse import urlparse
                d = urlparse(d).netloc.lower()
            if d and d not in cleaned:
                cleaned.append(d)
        with db() as c:
            c.execute(
                "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('crawl_domains', ?)",
                (json.dumps(cleaned, ensure_ascii=False),),
            )
        return cleaned

    def run_crawl(
        self,
        *,
        owner_id: int | None,
        base_url: str = "https://www.phuket-vichit.go.th",
        seed_paths: tuple[str, ...] | None = None,
        max_pages: int = 50,
        use_sitemap: bool = True,
        download_attachments: bool = True,
        client=None,
        resolver=None,
        delay_seconds: float = 1.0,
    ) -> dict:
        from urllib.parse import urlparse
        import httpx
        from db import get_crawl_cache_for_origin
        from ingest.crawler import DEFAULT_SEED_PATHS, crawl_site
        from ingest.robots import USER_AGENT, Robots
        from ingest.web_fetch import validate_url_ssrf

        parsed = urlparse(base_url)
        host = parsed.netloc.lower()
        state = self.get_crawl_state()
        allowed_bare = {d.lower().removeprefix("www.") for d in state["domains"]}
        if host not in state["domains"] and host.removeprefix("www.") not in allowed_bare:
            raise ValueError(f"โดเมน {host} ไม่อยู่ในรายการที่อนุญาต")

        # หากผู้ใช้ไม่ได้ระบุ seed_paths เอง ให้ใช้พาธใน URL (ถ้ามี) หรือ DEFAULT_SEED_PATHS เสมอ (ไม่จำค่าข้ามเว็บ)
        effective_seeds = seed_paths
        if not effective_seeds:
            if parsed.path and parsed.path not in ("", "/"):
                effective_seeds = (parsed.path.rstrip("/"),)
            else:
                effective_seeds = DEFAULT_SEED_PATHS


        now = time.time()
        with db() as c:
            c.execute(
                "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('crawl_status', ?)",
                (json.dumps({"state": "running", "started_at": now, "base_url": base_url}),),
            )

        own_client = client is None
        if own_client:
            client = httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=15.0, follow_redirects=False)

        try:
            origin = f"{parsed.scheme}://{parsed.netloc}"
            robots_url = f"{origin}/robots.txt"
            validate_url_ssrf(robots_url, resolver=resolver)
            try:
                r_resp = client.get(robots_url, follow_redirects=False)
                robots = Robots.from_response(r_resp.status_code, r_resp.text if r_resp.status_code < 300 else "")
            except httpx.HTTPError:
                robots = Robots.from_response(503)

            known_cache = get_crawl_cache_for_origin(origin)
            delay = max(delay_seconds, robots.crawl_delay() or 0.0)
            report = crawl_site(
                origin,
                seed_paths=effective_seeds,
                is_allowed=robots.can_fetch,
                client=client,
                resolver=resolver,
                max_pages=max(5, min(100, int(max_pages or 50))),
                delay_seconds=delay,
                download_attachments=bool(download_attachments),
                use_sitemap=bool(use_sitemap),
                extra_sitemaps=list(getattr(robots, "sitemaps", None) or []),
                known_cache=known_cache,
            )

            added = updated = unchanged = 0
            att_added = att_updated = att_unchanged = 0
            unchanged += report.not_modified_pages

            for doc in report.documents:
                _, act = self.upsert_url_document(
                    owner_id=owner_id,
                    url=doc.url,
                    title=doc.title,
                    text=doc.text,
                    section=doc.section,
                    etag=doc.etag,
                    last_modified=doc.last_modified,
                )
                if act == "added":
                    added += 1
                elif act == "updated":
                    updated += 1
                else:
                    unchanged += 1

            for att in report.downloaded_attachments:
                _, a_act = self.upsert_crawled_attachment(
                    owner_id=owner_id,
                    download_url=att.download_url,
                    source_page=att.source_page,
                    filename=att.filename,
                    ext=att.ext,
                    content=att.content,
                    etag=att.etag,
                    last_modified=att.last_modified,
                )
                if a_act == "added":
                    att_added += 1
                    added += 1
                elif a_act == "updated":
                    att_updated += 1
                    updated += 1
                elif a_act == "unchanged":
                    att_unchanged += 1
                    unchanged += 1

            blocked_list = [
                {
                    "source_page": b.source_page,
                    "download_url": b.download_url,
                    "blocked_url": b.blocked_url,
                }
                for b in report.blocked_attachments
            ]
            summary = {
                "state": "done",
                "finished_at": time.time(),
                "base_url": origin,
                "visited_pages": report.visited_pages,
                "discovered_from_feeds": report.discovered_from_feeds,
                "added": added,
                "updated": updated,
                "unchanged": unchanged,
                "attachments_ingested": att_added + att_updated,
                "blocked_count": len(blocked_list),
                "errors": report.errors[:10],
            }
            with db() as c:
                c.execute(
                    "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('crawl_status', ?)",
                    (json.dumps(summary, ensure_ascii=False),),
                )
                c.execute(
                    "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('crawl_blocked_pdfs', ?)",
                    (json.dumps(blocked_list, ensure_ascii=False),),
                )
                c.execute(
                    "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('crawl_options', ?)",
                    (
                        json.dumps(
                            {
                                "seed_paths": list(effective_seeds),
                                "max_pages": int(max_pages or 50),
                                "use_sitemap": bool(use_sitemap),
                                "download_attachments": bool(download_attachments),
                            },
                            ensure_ascii=False,
                        ),
                    ),
                )
            return summary
        except Exception as e:
            err_state = {"state": "failed", "finished_at": time.time(), "error": str(e)}
            with db() as c:
                c.execute(
                    "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('crawl_status', ?)",
                    (json.dumps(err_state, ensure_ascii=False),),
                )
            raise
        finally:
            if own_client:
                client.close()

    # ---------- ประมวลผลเบื้องหลัง ----------
    def _set(self, doc_id: str, **fields) -> None:
        ensure_phase2_columns()
        cols = ", ".join(f"{k} = ?" for k in fields)
        with db() as c:
            c.execute(f"UPDATE documents SET {cols}, updated_at = ? WHERE id = ?",
                      (*fields.values(), time.time(), doc_id))

    def _fail(self, doc_id: str, message: str) -> None:
        try:
            self._open().delete(where={"doc_id": doc_id})
            self.tables.drop_doc(doc_id)
        except Exception:
            log.warning("kb_cleanup_failed", extra={"fields": {"doc": doc_id}})
        self._set(doc_id, status="failed", error=message)

    def _splitter(self):
        return RecursiveCharacterTextSplitter(chunk_size=self.chunk_size, chunk_overlap=self.chunk_overlap)

    _ORG_HEADING_RE = re.compile(
        r"^\s*((?:ส่วน|ฝ่าย|ศูนย์|สำนักงาน|สำนัก|กอง|กลุ่มงาน|สายงาน|แผนก)[^\n|]{3,85})\s*$"
    )

    @classmethod
    def _split_preserving_table_headers_and_org(cls, text: str, splitter, active_org: str = "") -> tuple[list[str], str]:
        """หั่นข้อความเป็น Chunks โดย:
        1) หากตาราง Markdown ถูกตัดแบ่งข้าม Chunk จะแนบหัวตารางกำกับไว้ที่หัว Chunk ถัดไปอัตโนมัติ
        2) จดจำหัวข้อสังกัด/หน่วยงานล่าสุด (เช่น 'ส่วนขายและบริการลูกค้า สุราษฎร์ธานี') ส่งต่อไปยัง Chunk และหน้าถัดไป"""
        norm_text = normalize_broken_thai_pdf_text(text)
        raw_chunks = [c.strip() for c in splitter.split_text(norm_text) if c.strip()]
        if not raw_chunks:
            return [], active_org

        table_headers = []
        lines = norm_text.splitlines()
        pos = 0
        for i in range(len(lines) - 1):
            l1 = lines[i].strip()
            l2 = lines[i + 1].strip()
            if l1.startswith("|") and l1.endswith("|") and re.match(r"^\|\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|$", l2):
                table_headers.append((pos, f"{l1}\n{l2}"))
            pos += len(lines[i]) + 1

        out_chunks = []
        search_from = 0
        current_org = active_org

        for ch in raw_chunks:
            ch_lines = ch.splitlines()
            first_line = ch_lines[0].strip() if ch_lines else ""

            # ตรวจหาหัวข้อหน่วยงานภายใน Chunk นี้
            found_orgs_in_chunk = []
            for ln in ch_lines:
                s_ln = ln.strip()
                if not s_ln or re.match(r"^\d+\s+", s_ln):
                    continue
                m_org = cls._ORG_HEADING_RE.match(s_ln)
                if m_org and not any(w in s_ln for w in ("นักบริหาร", "นักปฏิบัติการ", "นายช่าง", "พนักงาน", "วิศวกร")):
                    found_orgs_in_chunk.append(m_org.group(1).strip())

            # หาก Chunk นี้เป็นรายการต่อเนื่องที่ยังไม่มีชื่อสังกัดตัวเอง ให้แปะสังกัดต่อเนื่องจาก Chunk/หน้าก่อนหน้าไว้ด้านบน
            prefix_parts = []
            if current_org and not found_orgs_in_chunk and current_org not in ch:
                prefix_parts.append(f"[สังกัดต่อเนื่อง: {current_org}]")

            if found_orgs_in_chunk:
                current_org = found_orgs_in_chunk[-1]

            has_sep = any(
                re.match(r"^\|\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|$", ln.strip())
                for ln in ch_lines[:3]
            )
            if table_headers and first_line.startswith("|") and not has_sep:
                idx_in_text = norm_text.find(ch[: min(40, len(ch))], search_from)
                if idx_in_text == -1:
                    idx_in_text = norm_text.find(ch[: min(40, len(ch))])
                if idx_in_text != -1:
                    search_from = idx_in_text
                    active_hdr = None
                    for h_pos, hdr_str in table_headers:
                        if h_pos <= idx_in_text:
                            active_hdr = hdr_str
                        else:
                            break
                    if active_hdr and active_hdr not in ch:
                        prefix_parts.append(active_hdr)

            if prefix_parts:
                ch = "\n".join(prefix_parts) + "\n" + ch
            out_chunks.append(ch)

        return out_chunks, current_org

    def _text_items(self, doc_id, filename, extracted) -> list:
        splitter, items = self._splitter(), []
        active_org = ""
        for loc, text in extracted.sections:
            source = f"{filename} ({loc})" if loc else filename
            meta = {"doc_id": doc_id, "filename": filename, "source": source}
            m_page = re.search(r"(\d+)", loc or "")
            if m_page:
                meta["page"] = int(m_page.group(1))
            pieces, active_org = self._split_preserving_table_headers_and_org(text, splitter, active_org=active_org)
            for piece in pieces:
                if piece.strip():
                    items.append((piece, piece, dict(meta)))
        return items

    def _table_items(self, doc_id, filename, path, ext, pre_sheets: list | None = None) -> tuple[list, str]:
        sheets = pre_sheets if pre_sheets is not None else extract_tables(path, ext)
        self.tables.drop_doc(doc_id)
        if not sheets:
            raise ExtractError("ไม่พบข้อมูลตารางในไฟล์ (ต้องมีแถวหัวคอลัมน์)")
        splitter, items, notes = self._splitter(), [], []
        from db import pop_pending_excel_dict, set_table_column_descriptions
        pending_dict = pop_pending_excel_dict(path) if path else {}
        norm_pending = {re.sub(r"[\s_]+", "", k.lower()): v for k, v in pending_dict.items()}

        for idx, (label, header, rows) in enumerate(sheets, 1):
            t = self.tables.create(doc_id, idx, filename, label, header, rows)

            if norm_pending:
                matched_desc = {}
                for col_n in t["columns"]:
                    nk = re.sub(r"[\s_]+", "", str(col_n).lower())
                    if nk in norm_pending:
                        matched_desc[col_n] = norm_pending[nk]
                if matched_desc:
                    set_table_column_descriptions(t["name"], matched_desc)

            note = f"ตาราง {t['name']}{' ' + label if label else ''} {len(t['rows']):,} แถว"
            if t["narrative"]:
                note += " บรรยาย: " + ", ".join(t["columns"][j] for j in t["narrative"])
            notes.append(note)
            where = f"{filename} ({label})" if label else filename
            key = t["key"]
            for i, r in enumerate(t["rows"], 1):
                ident = f"{t['columns'][key]}: {r[key]} | " if key is not None and r[key] else ""
                # ยุบรวมคอลัมน์ข้อความบรรยายของแถวเดียวกันเป็นก้อนเดียวก่อนหั่น (ลดจำนวน Chunk ลงหลายเท่าและได้บริบทครบทั้งแถว)
                row_parts = [f"{t['columns'][j]}: {r[j]}" for j in t["narrative"] if j != key and r[j]]
                if not row_parts:
                    continue
                combined_row_text = ident + " | ".join(row_parts)
                for piece in splitter.split_text(combined_row_text):
                    items.append((piece, f"[ตาราง {t['name']} _row={i}] {piece}",
                                  {"doc_id": doc_id, "filename": filename, "source": f"{where} แถว {i}"}))
        limit = int(get_env("MAX_NARRATIVE_CHUNKS", "60000") or 60000)
        if len(items) > limit:
            raise ExtractError(f"ข้อความบรรยายมีมากเกินกำหนด ({len(items):,} ชิ้น) กรุณาแบ่งไฟล์")
        return items, " | ".join(notes)


    def _add_vectors(self, doc_id, items) -> int:
        if not items:
            return 0
        t_emb = time.perf_counter()
        col, emb = self._open(), self._embedder()
        # ลบเวกเตอร์ชุดเก่าของเอกสารนี้ออกก่อนเสมอ ป้องกัน ChromaDB ค้างข้อความรุ่นเก่าตอน Rebuild
        try:
            col.delete(where={"doc_id": doc_id})
        except Exception:
            pass
        total = len(items)
        for i in range(0, total, 64):
            batch = items[i:i + 64]
            done_cnt = min(i + len(batch), total)
            pct = 70 + int((done_cnt / total) * 25)
            self._progress[doc_id] = {
                "stage": "embedding",
                "current": done_cnt,
                "total": total,
                "percent": pct,
                "label": f"สร้างเวกเตอร์ ({done_cnt}/{total} ชิ้น)",
            }
            col.upsert(
                ids=[f"{doc_id}:{i + k}" for k in range(len(batch))],
                documents=[b[1] for b in batch],
                embeddings=emb.embed_documents([b[0] for b in batch]),
                metadatas=[b[2] for b in batch],
            )
        return max(1, int((time.perf_counter() - t_emb) * 1000))

    def _ingest(self, doc_id: str) -> None:
        started = time.perf_counter()
        self._progress[doc_id] = {"stage": "starting", "percent": 5, "label": "เริ่มต้นอ่านไฟล์..."}
        try:
            with db() as c:
                row = c.execute("SELECT filename, stored_path, source_url, note FROM documents "
                                "WHERE id = ? AND status = 'processing'", (doc_id,)).fetchone()
            if not row:
                return
            path, filename = row["stored_path"], row["filename"]
            source_url = row["source_url"] or ""
            ext = os.path.splitext(path)[1].lower()
            pages = ocr_pages = ocr_ms = 0
            ocr_model_label = ""
            note = row["note"]

            def _on_extract_progress(stage: str, cur: int, tot: int, label: str):
                ratio = (cur / tot) if tot > 0 else 0.0
                pct = 8 + int(ratio * 60)
                self._progress[doc_id] = {
                    "stage": stage,
                    "current": cur,
                    "total": tot,
                    "percent": min(68, max(8, pct)),
                    "label": label,
                }

            if ext in TABLE_EXTS:
                t_tbl = time.perf_counter()
                self._progress[doc_id] = {"stage": "table", "percent": 25, "label": "กำลังนำเข้าตาราง SQL..."}
                items, note = self._table_items(doc_id, filename, path, ext)
                ocr_ms = max(1, int((time.perf_counter() - t_tbl) * 1000))
                ocr_model_label = "sql-table"
            else:
                extracted = extract_text(path, ext, on_progress=_on_extract_progress)
                # --- หากในไฟล์ PDF/DOCX มีตารางโครงสร้างชัดเจน ให้นำเข้า SQLite (tables.sqlite) อัตโนมัติ ---
                if getattr(extracted, "auto_tables", None) and getattr(self, "tables", None) is not None:
                    try:
                        _, tbl_note = self._table_items(doc_id, filename, path, ext, pre_sheets=extracted.auto_tables)
                        if tbl_note:
                            note = f"{note} | {tbl_note}" if note else tbl_note
                    except Exception as e:
                        log.warning("auto_table_skip", extra={"fields": {"err": str(e)}})

                items = self._text_items(doc_id, filename, extracted)

                pages, ocr_pages = extracted.pages, extracted.ocr_pages
                ocr_ms = extracted.extract_ms
                ocr_model_label = extracted.ocr_engine if ocr_pages > 0 else "direct-text"
                if not items:
                    raise ExtractError("ไม่พบข้อความในไฟล์ (ไฟล์ว่าง หรือเป็นภาพที่ OCR อ่านไม่ได้)")

            self._progress[doc_id] = {
                "stage": "embedding",
                "current": 0,
                "total": len(items),
                "percent": 70,
                "label": f"กำลังสร้างเวกเตอร์ (0/{len(items)} ชิ้น)...",
            }
            embed_ms = self._add_vectors(doc_id, items)

            self._progress[doc_id] = {"stage": "fts", "percent": 97, "label": "กำลังสร้างดัชนีคำค้น Hybrid FTS5..."}
            fts_chunks = [
                {"chunk_id": f"{doc_id}:{idx}", "page": b[2].get("page", ""), "text": b[1]}
                for idx, b in enumerate(items)
            ]
            index_chunks_to_fts(doc_id, filename, fts_chunks, source_url=source_url)

            total_ms = max(1, int((time.perf_counter() - started) * 1000))
            emb_label = embedding_id()
            self._set(
                doc_id,
                status="ready",
                error=None,
                chunks=len(items),
                pages=pages,
                ocr_pages=ocr_pages,
                note=note,
                ocr_model=ocr_model_label,
                embedding_model=emb_label,
                ocr_ms=ocr_ms,
                embed_ms=embed_ms,
                total_ms=total_ms,
            )
            log.info("kb_ingested", extra={"fields": {
                "doc": doc_id, "chunks": len(items), "ocr_pages": ocr_pages,
                "ocr_ms": ocr_ms, "embed_ms": embed_ms, "ms": total_ms}})
        except ExtractError as e:
            self._fail(doc_id, str(e))
        except Exception:
            log.exception("kb_ingest_error", extra={"fields": {"doc": doc_id}})
            self._fail(doc_id, "ประมวลผลไม่สำเร็จ กรุณาลองใหม่ หรือแจ้งผู้ดูแลระบบ")
        finally:
            self._progress.pop(doc_id, None)

    # ---------- เริ่มระบบ / ปิดระบบ ----------
    def start(self) -> None:
        ensure_phase2_columns()
        self.load_saved_settings()
        with db() as c:
            c.execute("UPDATE documents SET status = 'failed', updated_at = ?, "
                      "error = 'ถูกขัดจังหวะเมื่อเซิร์ฟเวอร์รีสตาร์ต กรุณาลบแล้วอัปโหลดใหม่' "
                      "WHERE status = 'processing'", (time.time(),))
        self._import_legacy()

    def _import_legacy(self) -> None:
        path = get_env("KNOWLEDGE_FILE", "knowledge.txt")
        with db() as c:
            if c.execute("SELECT 1 FROM app_meta WHERE key = 'legacy_import'").fetchone():
                return
            has_docs = c.execute("SELECT COUNT(*) FROM documents").fetchone()[0] > 0
            if has_docs:
                c.execute("INSERT OR IGNORE INTO app_meta (key, value) VALUES ('legacy_import', 'skipped')")
                return
        if not path or not os.path.isfile(path):
            return
        os.makedirs(self.upload_dir, mode=0o700, exist_ok=True)
        dest = os.path.join(self.upload_dir, uuid.uuid4().hex + ".txt")
        shutil.copyfile(path, dest)
        os.chmod(dest, 0o600)
        with open(dest, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        self.add_file(owner_id=None, filename=os.path.basename(path), stored_path=dest,
                      size=os.path.getsize(dest), sha256=digest)
        with db() as c:
            c.execute("INSERT OR IGNORE INTO app_meta (key, value) VALUES ('legacy_import', 'done')")

    def drain(self, timeout: float = 120) -> None:
        self._executor.submit(lambda: None).result(timeout=timeout)

    def rebuild(self) -> None:
        if self._col is not None:
            raise RuntimeError("เรียก rebuild ได้ก่อนเปิดใช้ฐานความรู้เท่านั้น")
        shutil.rmtree(self.chroma_dir, ignore_errors=True)
        self.tables.reset()
        with db() as c:
            ids = [r["id"] for r in c.execute(
                "SELECT id FROM documents WHERE stored_path IS NOT NULL ORDER BY created_at")]
            c.execute("UPDATE documents SET status = 'processing', error = NULL, chunks = 0, note = NULL, "
                      "updated_at = ? WHERE stored_path IS NOT NULL", (time.time(),))
        for n, doc_id in enumerate(ids, 1):
            self._ingest(doc_id)
            d = next(x for x in self.list_documents() if x["id"] == doc_id)
            print(f"[{n}/{len(ids)}] {d['filename']}: {d['status']} {d['error'] or d['note'] or ''}")

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    # ---------- ตั้งค่าระบบ (โมเดล / Embedding / OCR / Connections / Tavily / ตาราง) ----------
    def load_saved_settings(self) -> dict:
        from providers import set_runtime_overrides
        ensure_seeded_api_connections()
        with db() as c:
            row = c.execute("SELECT value FROM app_meta WHERE key = 'app_settings'").fetchone()
        saved = {}
        if row and row["value"]:
            try:
                saved = json.loads(row["value"])
            except json.JSONDecodeError:
                saved = {}
        env_dict = dict(saved.get("env", {}))

        # ซิงค์คีย์ Tavily จากตาราง api_connections เข้า os.environ เพื่อให้ web_search tool ใช้งานได้เสมอ
        tav_conn = get_api_connection("tavily", include_secret=True)
        if tav_conn and tav_conn.get("api_key"):
            os.environ["TAVILY_API_KEY"] = str(tav_conn["api_key"])
            env_dict.setdefault("TAVILY_API_KEY", str(tav_conn["api_key"]))
        elif env_dict.get("TAVILY_API_KEY"):
            os.environ["TAVILY_API_KEY"] = str(env_dict["TAVILY_API_KEY"])

        set_runtime_overrides(env_dict)
        if "chunk_size" in saved:
            self.chunk_size = int(saved["chunk_size"])
        if "chunk_overlap" in saved:
            self.chunk_overlap = int(saved["chunk_overlap"])
        if "top_k" in saved:
            self.k = int(saved["top_k"])
        return saved

    @staticmethod
    def _mask_key(val: str | None) -> str:
        if not val or len(val) < 6:
            return ""
        return val[:4] + "•" * 16 + val[-3:]

    def get_settings_view(self) -> dict:
        from providers import (
            embedding_id,
            get_env,
            list_dynamic_provider_ids,
            list_matcha_models,
        )
        active_tag = self._tag or embedding_id()
        expected_key = f"{embedding_id()}|{self.chunk_size}|{self.chunk_overlap}"
        expected_col = "kb_" + hashlib.sha256(expected_key.encode()).hexdigest()[:12]
        current_col = self._col.name if self._col is not None else expected_col

        connections = list_api_connections(include_secret=False)
        llm_provider_options = []
        embedding_provider_options = []
        for c_item in connections:
            cid = str(c_item.get("id") or "").strip().lower()
            cat = str(c_item.get("category") or "").strip().lower()
            if cat == "llm":
                llm_provider_options.append(
                    {
                        "id": cid,
                        "label": f"{cid} — {c_item.get('name') or cid}",
                        "default_model": c_item.get("default_model") or "",
                        "url": c_item.get("url") or "",
                    }
                )
            elif cat == "embedding":
                opt_id = cid[4:] if cid in ("emb_huggingface", "emb_matcha", "emb_openrouter", "emb_gemini", "emb_custom") else cid
                embedding_provider_options.append(
                    {
                        "id": opt_id,
                        "conn_id": cid,
                        "label": f"{opt_id} — {c_item.get('name') or opt_id}",
                        "default_model": c_item.get("default_model") or "",
                        "url": c_item.get("url") or "",
                    }
                )

        dyn_llm_ids = list_dynamic_provider_ids("llm")
        dyn_emb_ids = list_dynamic_provider_ids("embedding")
        cur_llm = (get_env("LLM_PROVIDER", "groq") or "groq").lower()
        cur_emb = (get_env("EMBEDDING_PROVIDER", "huggingface") or "huggingface").lower()
        cur_dyn_llm_conn = get_api_connection(cur_llm, include_secret=False)
        cur_dyn_emb_conn = get_api_connection(cur_emb, include_secret=False) or get_api_connection(f"emb_{cur_emb}", include_secret=False)

        return {
            "llm_provider": cur_llm,
            "llm_providers": dyn_llm_ids,
            "llm_provider_options": llm_provider_options,
            "groq_model": get_env("GROQ_MODEL", "openai/gpt-oss-20b") or "openai/gpt-oss-20b",
            "gemini_model": get_env("GEMINI_MODEL", "gemini-2.5-flash") or "gemini-2.5-flash",
            "matcha_model": get_env("MATCHA_MODEL", "gpt-4o-mini") or "gpt-4o-mini",
            "openrouter_model": get_env("OPENROUTER_MODEL", "openai/gpt-4o-mini") or "openai/gpt-4o-mini",
            "custom_base_url": get_env("CUSTOM_BASE_URL", "http://localhost:11434/v1") or "http://localhost:11434/v1",
            "custom_model": get_env("CUSTOM_MODEL", "gpt-4o-mini") or "gpt-4o-mini",
            "dynamic_llm_model": get_env("DYNAMIC_LLM_MODEL", "") or (cur_dyn_llm_conn.get("default_model", "") if cur_dyn_llm_conn else ""),
            "temperature": float(get_env("TEMPERATURE", "0.1") or 0.1),
            "embedding_provider": cur_emb,
            "embedding_providers": dyn_emb_ids,
            "embedding_provider_options": embedding_provider_options,
            "hf_embedding_model": get_env(
                "HF_EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
            ),
            "gemini_embedding_model": get_env("GEMINI_EMBEDDING_MODEL", "models/gemini-embedding-001"),
            "matcha_embedding_model": get_env("MATCHA_EMBEDDING_MODEL", "Qwen3-Embedding-4B"),
            "openrouter_embedding_model": get_env("OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small"),
            "custom_embedding_model": get_env("CUSTOM_EMBEDDING_MODEL", "bge-m3"),
            "dynamic_embedding_model": get_env("DYNAMIC_EMBEDDING_MODEL", "") or (cur_dyn_emb_conn.get("default_model", "") if cur_dyn_emb_conn else ""),
            "chunk_size": self.chunk_size,
            "chunk_overlap": self.chunk_overlap,
            "top_k": self.k,
            "kb_max_distance": _max_distance(),
            "ocr_provider": (get_env("OCR_PROVIDER", "tesseract") or "tesseract").lower(),
            "ocr_vision_model": get_env("OCR_VISION_MODEL", "ict-vllm/typhoon-ocr-1-5") or "ict-vllm/typhoon-ocr-1-5",
            "search_provider": (get_env("SEARCH_PROVIDER", "tavily") or "tavily").lower(),
            "search_allowed_domains": get_env("SEARCH_ALLOWED_DOMAINS", "") or "",
            "crawl_domains": self.get_crawl_state()["domains"],
            "needs_rebuild": current_col != expected_col,
            "active_embedding_id": active_tag,
            "matcha_models": list_matcha_models(),
            "tables": self.tables.list_tables_meta(),
            "connections": connections,
        }

    def update_connection(
        self,
        conn_id: str,
        url: str | None,
        api_key: str | None,
        name: str | None = None,
        default_model: str | None = None,
        auth_header: str | None = None,
        resource_id: str | None = None,
    ) -> dict:
        from providers import get_runtime_overrides, set_runtime_overrides
        cid = conn_id.strip().lower()
        existing = get_api_connection(cid, include_secret=True)
        if not existing:
            raise ValueError(f"ไม่พบการเชื่อมต่อรหัส: {cid}")

        upsert_api_connection(
            cid,
            name=name,
            url=url,
            api_key=api_key,
            default_model=default_model,
            auth_header=auth_header,
            resource_id=resource_id,
        )

        # ซิงค์กับ Runtime Overrides ด้วยกรณีเป็นรหัสมาตรฐานเพื่อให้ทุกโมดูลเห็นค่าใหม่ตรงกันทันที
        base_cid = cid[4:] if cid.startswith("emb_") else cid
        url_key_map = {
            "matcha": ("MATCHA_BASE_URL", "MATCHA_API_KEY", "MATCHA_EMBEDDING_MODEL" if cid.startswith("emb_") else "MATCHA_MODEL"),
            "openrouter": ("OPENROUTER_BASE_URL", "OPENROUTER_API_KEY", "OPENROUTER_EMBEDDING_MODEL" if cid.startswith("emb_") else "OPENROUTER_MODEL"),
            "groq": (None, "GROQ_API_KEY", "GROQ_MODEL"),
            "gemini": (None, "GOOGLE_API_KEY", "GEMINI_EMBEDDING_MODEL" if cid.startswith("emb_") else "GEMINI_MODEL"),
            "custom": ("CUSTOM_BASE_URL", "CUSTOM_API_KEY", "CUSTOM_EMBEDDING_MODEL" if cid.startswith("emb_") else "CUSTOM_MODEL"),
            "huggingface": (None, None, "HF_EMBEDDING_MODEL"),
            "tavily": ("TAVILY_BASE_URL", "TAVILY_API_KEY", None),
            "datagoth": ("DATAGOTH_BASE_URL", "DATAGOTH_API_KEY", None),
        }
        if base_cid in url_key_map:
            url_env, key_env, model_env = url_key_map[base_cid]
            updates = {}
            if url_env and url and url.strip():
                updates[url_env] = url.strip()
            if key_env and api_key is not None and api_key.strip() and "•" not in api_key:
                updates[key_env] = api_key.strip()
                os.environ[key_env] = api_key.strip()
            if model_env and default_model is not None and default_model.strip():
                updates[model_env] = default_model.strip()
            if base_cid == "datagoth" and resource_id is not None and resource_id.strip():
                updates["DATAGOTH_RESOURCE_ID"] = resource_id.strip()
                os.environ["DATAGOTH_RESOURCE_ID"] = resource_id.strip()
            if updates:
                set_runtime_overrides(updates)
                saved = {
                    "env": get_runtime_overrides(),
                    "chunk_size": self.chunk_size,
                    "chunk_overlap": self.chunk_overlap,
                    "top_k": self.k,
                }
                with db() as c:
                    c.execute(
                        "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('app_settings', ?)",
                        (json.dumps(saved, ensure_ascii=False),),
                    )

        # หากแก้ URL/Model ของ Embedding ที่กำลังใช้งานอยู่ ให้รีเซ็ต instance เพื่อให้โหลดค่าใหม่ทันที
        with self._lock:
            self._emb = None
        return self.get_settings_view()

    def update_settings(self, payload: dict) -> dict:
        from providers import (
            EMBEDDING_PROVIDERS,
            LLM_PROVIDERS,
            embedding_id,
            get_runtime_overrides,
            list_dynamic_provider_ids,
            set_runtime_overrides,
        )

        chunk_size = int(payload.get("chunk_size", self.chunk_size))
        chunk_overlap = int(payload.get("chunk_overlap", self.chunk_overlap))
        top_k = int(payload.get("top_k", self.k))
        if chunk_size < 100 or chunk_size > 4000:
            raise ValueError("chunk_size ต้องอยู่ระหว่าง 100 ถึง 4000 ตัวอักษร")
        if chunk_overlap < 0 or chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap ต้องมีค่าตั้งแต่ 0 และน้อยกว่า chunk_size")
        if top_k < 1 or top_k > 20:
            raise ValueError("top_k ต้องอยู่ระหว่าง 1 ถึง 20")

        valid_llms = set(LLM_PROVIDERS) | set(list_dynamic_provider_ids("llm"))
        llm_prov = str(payload.get("llm_provider", "groq")).strip().lower()
        if llm_prov not in valid_llms and not get_api_connection(llm_prov):
            raise ValueError(f"ไม่รู้จัก LLM provider: {llm_prov}")

        valid_embs = set(EMBEDDING_PROVIDERS) | set(list_dynamic_provider_ids("embedding"))
        emb_prov = str(payload.get("embedding_provider", "huggingface")).strip().lower()
        base_emb = emb_prov[4:] if emb_prov.startswith("emb_") else emb_prov
        if emb_prov not in valid_embs and base_emb not in valid_embs and not get_api_connection(emb_prov):
            raise ValueError(f"ไม่รู้จัก Embedding provider: {emb_prov}")

        dist = float(payload.get("kb_max_distance", _max_distance()))
        if not (0.05 <= dist <= 2.0):
            raise ValueError("KB_MAX_DISTANCE ต้องอยู่ระหว่าง 0.05 ถึง 2.0")

        ocr_prov = str(payload.get("ocr_provider", "tesseract")).lower()
        if ocr_prov not in ("tesseract", "openthai", "vision"):
            raise ValueError("ocr_provider ต้องเป็น tesseract, openthai หรือ vision")

        old_key = f"{embedding_id()}|{self.chunk_size}|{self.chunk_overlap}"

        dyn_llm_model = payload.get("dynamic_llm_model")
        if dyn_llm_model and llm_prov not in ("groq", "gemini", "matcha", "openrouter", "custom"):
            upsert_api_connection(llm_prov, default_model=str(dyn_llm_model).strip())

        dyn_emb_model = payload.get("dynamic_embedding_model")
        if dyn_emb_model and base_emb not in ("huggingface", "gemini", "matcha", "openrouter", "custom"):
            upsert_api_connection(emb_prov, default_model=str(dyn_emb_model).strip())

        env_map = {
            "LLM_PROVIDER": llm_prov,
            "GROQ_MODEL": payload.get("groq_model"),
            "GEMINI_MODEL": payload.get("gemini_model"),
            "MATCHA_MODEL": payload.get("matcha_model"),
            "OPENROUTER_MODEL": payload.get("openrouter_model"),
            "CUSTOM_BASE_URL": payload.get("custom_base_url"),
            "CUSTOM_MODEL": payload.get("custom_model"),
            "DYNAMIC_LLM_MODEL": dyn_llm_model,
            "TEMPERATURE": payload.get("temperature", 0.1),
            "EMBEDDING_PROVIDER": emb_prov,
            "HF_EMBEDDING_MODEL": payload.get("hf_embedding_model"),
            "GEMINI_EMBEDDING_MODEL": payload.get("gemini_embedding_model"),
            "MATCHA_EMBEDDING_MODEL": payload.get("matcha_embedding_model"),
            "OPENROUTER_EMBEDDING_MODEL": payload.get("OPENROUTER_EMBEDDING_MODEL") or payload.get("openrouter_embedding_model"),
            "CUSTOM_EMBEDDING_MODEL": payload.get("custom_embedding_model"),
            "DYNAMIC_EMBEDDING_MODEL": dyn_emb_model,
            "KB_MAX_DISTANCE": dist,
            "OCR_PROVIDER": ocr_prov,
            "OCR_VISION_MODEL": payload.get("ocr_vision_model"),
            "SEARCH_ALLOWED_DOMAINS": payload.get("search_allowed_domains", ""),
        }

        set_runtime_overrides(env_map)

        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.k = top_k

        if "crawl_domains" in payload and isinstance(payload["crawl_domains"], list):
            self.set_crawl_domains(payload["crawl_domains"])

        saved = {
            "env": get_runtime_overrides(),
            "chunk_size": self.chunk_size,
            "chunk_overlap": self.chunk_overlap,
            "top_k": self.k,
        }
        with db() as c:
            c.execute(
                "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('app_settings', ?)",
                (json.dumps(saved, ensure_ascii=False),),
            )

        new_key = f"{embedding_id()}|{self.chunk_size}|{self.chunk_overlap}"
        if new_key != old_key:
            with self._lock:
                self._col = None
                self._emb = None
        return self.get_settings_view()

    def rebuild_online(self) -> int:
        try:
            self._open()
        except Exception:
            pass
        with self._lock:
            if self._client is not None and self._col is not None:
                try:
                    self._client.delete_collection(self._col.name)
                except Exception:
                    pass
            self._col = None
            self._emb = None

        with db() as c:
            ids = [
                r["id"]
                for r in c.execute(
                    "SELECT id FROM documents WHERE stored_path IS NOT NULL ORDER BY created_at"
                )
            ]
            c.execute(
                "UPDATE documents SET status = 'processing', error = NULL, chunks = 0, "
                "updated_at = ? WHERE stored_path IS NOT NULL",
                (time.time(),),
            )
        for doc_id in ids:
            self._executor.submit(self._ingest, doc_id)
        return len(ids)

    def update_table_narrative(self, table_name: str, narrative_cols: list[str]) -> dict:
        t = self.tables.set_narrative_columns(table_name, narrative_cols)
        doc_id = t["doc_id"]
        with db() as c:
            c.execute(
                "UPDATE documents SET status = 'processing', error = NULL, updated_at = ? WHERE id = ?",
                (time.time(), doc_id),
            )
        try:
            self._open().delete(where={"doc_id": doc_id})
        except Exception:
            pass
        self._executor.submit(self._ingest, doc_id)
        return {"table": table_name, "doc_id": doc_id, "narrative": narrative_cols}


if __name__ == "__main__":
    import sys
    from db import init_db
    if sys.argv[1:] != ["rebuild"]:
        sys.exit("ใช้: python -m knowledge rebuild   (หยุดเซิร์ฟเวอร์ก่อน)")
    init_db()
    KnowledgeBase().rebuild()
