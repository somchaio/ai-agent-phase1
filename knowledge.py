# ==================== 2. ไฟล์ knowledge.py (ฉบับเต็ม) ====================
"""knowledge.py - ฐานความรู้หลายเอกสาร
ไฟล์ต้นฉบับ: data/uploads | เวกเตอร์: Chroma | คำสำคัญตรงตัว: SQLite FTS5 | ทะเบียนและสถานะ: ตาราง documents ใน app.sqlite
ใช้เป็น retriever ของ Agent ได้โดยตรง (มีเมธอด invoke)"""
import hashlib
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

from db import (
    db,
    delete_doc_from_fts,
    ensure_phase2_columns,
    get_extended_settings,
    index_chunks_to_fts,
    save_extended_settings,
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
                "COALESCE(d.embedding_model, ?) AS embedding_model, u.username AS owner "
                "FROM documents d LEFT JOIN users u ON u.id = d.owner_id "
                "ORDER BY d.created_at DESC",
                (current_emb,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_document(self, doc_id: str) -> dict | None:
        with db() as c:
            row = c.execute("SELECT id, owner_id, status, stored_path FROM documents WHERE id = ?",
                            (doc_id,)).fetchone()
        return dict(row) if row else None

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
            c.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
        if doc["stored_path"]:
            try:
                os.remove(doc["stored_path"])
            except FileNotFoundError:
                pass

    # ---------- นำเข้าจากเว็บ / Crawl (แนวทาง A + B) ----------
    def upsert_url_document(
        self,
        *,
        owner_id: int | None,
        url: str,
        title: str,
        text: str,
        section: str = "news",
    ) -> tuple[str, str]:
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
        self._executor.submit(self._ingest, doc_id)
        return doc_id, "added"

    def get_crawl_state(self) -> dict:
        default_domains = ["www.phuket-vichit.go.th"]
        with db() as c:
            rows = dict(
                c.execute(
                    "SELECT key, value FROM app_meta WHERE key IN ('crawl_domains', 'crawl_status', 'crawl_blocked_pdfs')"
                ).fetchall()
            )
        domains = json.loads(rows["crawl_domains"]) if "crawl_domains" in rows else default_domains
        status = json.loads(rows["crawl_status"]) if "crawl_status" in rows else {"state": "idle"}
        blocked = json.loads(rows["crawl_blocked_pdfs"]) if "crawl_blocked_pdfs" in rows else []
        return {"domains": domains, "status": status, "blocked_pdfs": blocked}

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
        client=None,
        resolver=None,
        delay_seconds: float = 1.0,
    ) -> dict:
        from urllib.parse import urlparse
        import httpx
        from ingest.crawler import DEFAULT_SEED_PATHS, crawl_site
        from ingest.robots import USER_AGENT, Robots
        from ingest.web_fetch import validate_url_ssrf

        parsed = urlparse(base_url)
        host = parsed.netloc.lower()
        state = self.get_crawl_state()
        if host not in state["domains"]:
            raise ValueError(f"โดเมน {host} ไม่อยู่ในรายการที่อนุญาต")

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

            delay = max(delay_seconds, robots.crawl_delay() or 0.0)
            report = crawl_site(
                origin,
                seed_paths=seed_paths or DEFAULT_SEED_PATHS,
                is_allowed=robots.can_fetch,
                client=client,
                resolver=resolver,
                delay_seconds=delay,
            )

            added = updated = unchanged = 0
            for doc in report.documents:
                _, act = self.upsert_url_document(
                    owner_id=owner_id,
                    url=doc.url,
                    title=doc.title,
                    text=doc.text,
                    section=doc.section,
                )
                if act == "added":
                    added += 1
                elif act == "updated":
                    updated += 1
                else:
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
                "added": added,
                "updated": updated,
                "unchanged": unchanged,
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
            delete_doc_from_fts(doc_id)
        except Exception:
            log.warning("kb_cleanup_failed", extra={"fields": {"doc": doc_id}})
        self._set(doc_id, status="failed", error=message)

    def _splitter(self):
        return RecursiveCharacterTextSplitter(chunk_size=self.chunk_size, chunk_overlap=self.chunk_overlap)

    def _text_items(self, doc_id, filename, extracted) -> list:
        splitter, items = self._splitter(), []
        for loc, text in extracted.sections:
            source = f"{filename} ({loc})" if loc else filename
            meta = {"doc_id": doc_id, "filename": filename, "source": source}
            m_page = re.search(r"(\d+)", loc or "")
            if m_page:
                meta["page"] = int(m_page.group(1))
            for piece in splitter.split_text(text):
                if piece.strip():
                    items.append((piece, piece, dict(meta)))
        return items

    def _table_items(self, doc_id, filename, path, ext) -> tuple[list, str]:
        sheets = extract_tables(path, ext)
        if not sheets:
            raise ExtractError("ไม่พบข้อมูลตารางในไฟล์ (ต้องมีแถวหัวคอลัมน์)")
        splitter, items, notes = self._splitter(), [], []
        for idx, (label, header, rows) in enumerate(sheets, 1):
            t = self.tables.create(doc_id, idx, filename, label, header, rows)
            note = f"ตาราง {t['name']}{' ' + label if label else ''} {len(t['rows']):,} แถว"
            if t["narrative"]:
                note += " บรรยาย: " + ", ".join(t["columns"][j] for j in t["narrative"])
            notes.append(note)
            where = f"{filename} ({label})" if label else filename
            key = t["key"]
            for i, r in enumerate(t["rows"], 1):
                ident = f"{t['columns'][key]}: {r[key]} | " if key is not None and r[key] else ""
                for j in t["narrative"]:
                    if not r[j]:
                        continue
                    for piece in splitter.split_text(f"{ident}{t['columns'][j]}: {r[j]}"):
                        items.append((piece, f"[ตาราง {t['name']} _row={i}] {piece}",
                                      {"doc_id": doc_id, "filename": filename, "source": f"{where} แถว {i}"}))
        limit = int(get_env("MAX_NARRATIVE_CHUNKS", "20000") or 20000)
        if len(items) > limit:
            raise ExtractError(f"ข้อความบรรยายมีมากเกินกำหนด ({len(items):,} ชิ้น) กรุณาแบ่งไฟล์")
        return items, " | ".join(notes)

    def _add_vectors(self, doc_id, items) -> None:
        if not items:
            return
        col, emb = self._open(), self._embedder()
        for i in range(0, len(items), 64):
            batch = items[i:i + 64]
            col.add(ids=[f"{doc_id}:{i + k}" for k in range(len(batch))],
                    documents=[b[1] for b in batch],
                    embeddings=emb.embed_documents([b[0] for b in batch]),
                    metadatas=[b[2] for b in batch])

    def _ingest(self, doc_id: str) -> None:
        started = time.perf_counter()
        try:
            with db() as c:
                row = c.execute("SELECT filename, stored_path, source_url, note FROM documents "
                                "WHERE id = ? AND status = 'processing'", (doc_id,)).fetchone()
            if not row:
                return
            path, filename = row["stored_path"], row["filename"]
            source_url = row["source_url"] or ""
            ext = os.path.splitext(path)[1].lower()
            pages = ocr_pages = 0
            note = None
            if ext in TABLE_EXTS:
                items, note = self._table_items(doc_id, filename, path, ext)
            else:
                extracted = extract_text(path, ext)
                items = self._text_items(doc_id, filename, extracted)
                pages, ocr_pages = extracted.pages, extracted.ocr_pages
                if not items:
                    raise ExtractError("ไม่พบข้อความในไฟล์ (ไฟล์ว่าง หรือเป็นภาพที่ OCR อ่านไม่ได้)")

                current_note = row["note"] or ""
                if ocr_pages > 0 and getattr(extracted, "ocr_engine", None):
                    ocr_tag = f"OCR: {extracted.ocr_engine}"
                    if ocr_tag not in current_note:
                        note = f"{current_note} | {ocr_tag}".strip(" |") if current_note else ocr_tag
                    else:
                        note = current_note
                else:
                    note = row["note"]

            self._add_vectors(doc_id, items)
            fts_chunks = [
                {
                    "chunk_id": f"{doc_id}:{idx}",
                    "page": b[2].get("page", ""),
                    "text": b[1],
                }
                for idx, b in enumerate(items)
            ]
            index_chunks_to_fts(doc_id, filename, fts_chunks, source_url=source_url)

            emb_label = embedding_id()
            self._set(
                doc_id,
                status="ready",
                error=None,
                chunks=len(items),
                pages=pages,
                ocr_pages=ocr_pages,
                note=note,
                embedding_model=emb_label,
            )
            log.info("kb_ingested", extra={"fields": {
                "doc": doc_id, "chunks": len(items), "ocr_pages": ocr_pages,
                "ms": int((time.perf_counter() - started) * 1000)}})
        except ExtractError as e:
            self._fail(doc_id, str(e))
        except Exception:
            log.exception("kb_ingest_error", extra={"fields": {"doc": doc_id}})
            self._fail(doc_id, "ประมวลผลไม่สำเร็จ กรุณาลองใหม่ หรือแจ้งผู้ดูแลระบบ")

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
            try:
                c.execute("DELETE FROM kb_chunks_fts")
            except Exception:
                pass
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
        with db() as c:
            row = c.execute("SELECT value FROM app_meta WHERE key = 'app_settings'").fetchone()
        if not row or not row["value"]:
            return {}
        try:
            saved = json.loads(row["value"])
        except json.JSONDecodeError:
            return {}
        env_dict = saved.get("env", {})
        set_runtime_overrides(env_dict)
        if env_dict.get("TAVILY_API_KEY"):
            os.environ["TAVILY_API_KEY"] = str(env_dict["TAVILY_API_KEY"])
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
        from providers import EMBEDDING_PROVIDERS, LLM_PROVIDERS, embedding_id, get_env, list_matcha_models
        active_tag = self._tag or embedding_id()
        expected_key = f"{embedding_id()}|{self.chunk_size}|{self.chunk_overlap}"
        expected_col = "kb_" + hashlib.sha256(expected_key.encode()).hexdigest()[:12]
        current_col = self._col.name if self._col is not None else expected_col

        connections = [
            {
                "id": "matcha",
                "name": "Matcha (NT AI Gateway)",
                "url": get_env("MATCHA_BASE_URL", "https://aigateway.ntictsolution.com/v1") or "",
                "has_key": bool(get_env("MATCHA_API_KEY", "")),
                "masked_key": self._mask_key(get_env("MATCHA_API_KEY", "")),
                "api_type": "Chat Completions / Embeddings / Vision OCR",
                "category": "llm",
            },
            {
                "id": "openrouter",
                "name": "OpenRouter API",
                "url": get_env("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1") or "",
                "has_key": bool(get_env("OPENROUTER_API_KEY", "")),
                "masked_key": self._mask_key(get_env("OPENROUTER_API_KEY", "")),
                "api_type": "Chat Completions / Embeddings",
                "category": "llm",
            },
            {
                "id": "groq",
                "name": "Groq Cloud API",
                "url": "https://api.groq.com/openai/v1",
                "has_key": bool(get_env("GROQ_API_KEY", "")),
                "masked_key": self._mask_key(get_env("GROQ_API_KEY", "")),
                "api_type": "Chat Completions",
                "category": "llm",
            },
            {
                "id": "gemini",
                "name": "Google Gemini API",
                "url": "https://generativelanguage.googleapis.com",
                "has_key": bool(get_env("GOOGLE_API_KEY", "")),
                "masked_key": self._mask_key(get_env("GOOGLE_API_KEY", "")),
                "api_type": "Chat / Embeddings",
                "category": "llm",
            },
            {
                "id": "custom",
                "name": "Custom / Ollama API Gateway",
                "url": get_env("CUSTOM_BASE_URL", "http://localhost:11434/v1") or "",
                "has_key": bool(get_env("CUSTOM_API_KEY", "")),
                "masked_key": self._mask_key(get_env("CUSTOM_API_KEY", "")),
                "api_type": "OpenAI-Compatible",
                "category": "llm",
            },
            {
                "id": "tavily",
                "name": "Tavily Web Search & Crawling API",
                "url": get_env("TAVILY_BASE_URL", "https://api.tavily.com") or "https://api.tavily.com",
                "has_key": bool(get_env("TAVILY_API_KEY", "")),
                "masked_key": self._mask_key(get_env("TAVILY_API_KEY", "")),
                "api_type": "Web Search / Crawling",
                "category": "web_search",
            },
        ]

        ext_cfg = get_extended_settings()
        for cg in ext_cfg.get("custom_connections") or []:
            raw_k = cg.get("api_key", "")
            connections.append(
                {
                    "id": cg["id"],
                    "name": cg["name"],
                    "url": cg.get("url", ""),
                    "default_model": cg.get("default_model", ""),
                    "has_key": bool(raw_k),
                    "masked_key": self._mask_key(raw_k),
                    "api_type": cg.get("api_type", "OpenAI-Compatible Gateway"),
                    "category": cg.get("category", "llm"),
                    "is_custom_added": True,
                }
            )

        return {
            "llm_provider": (get_env("LLM_PROVIDER", "groq") or "groq").lower(),
            "llm_providers": LLM_PROVIDERS,
            "groq_model": get_env("GROQ_MODEL", "openai/gpt-oss-20b") or "openai/gpt-oss-20b",
            "gemini_model": get_env("GEMINI_MODEL", "gemini-2.5-flash") or "gemini-2.5-flash",
            "matcha_model": get_env("MATCHA_MODEL", "gpt-4o-mini") or "gpt-4o-mini",
            "openrouter_model": get_env("OPENROUTER_MODEL", "openai/gpt-4o-mini") or "openai/gpt-4o-mini",
            "custom_base_url": get_env("CUSTOM_BASE_URL", "http://localhost:11434/v1") or "http://localhost:11434/v1",
            "custom_model": get_env("CUSTOM_MODEL", "gpt-4o-mini") or "gpt-4o-mini",
            "temperature": float(get_env("TEMPERATURE", "0.1") or 0.1),
            "embedding_provider": (get_env("EMBEDDING_PROVIDER", "huggingface") or "huggingface").lower(),
            "embedding_providers": EMBEDDING_PROVIDERS,
            "hf_embedding_model": get_env(
                "HF_EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
            ),
            "gemini_embedding_model": get_env("GEMINI_EMBEDDING_MODEL", "models/gemini-embedding-001"),
            "matcha_embedding_model": get_env("MATCHA_EMBEDDING_MODEL", "Qwen3-Embedding-4B"),
            "openrouter_embedding_model": get_env("OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small"),
            "custom_embedding_model": get_env("CUSTOM_EMBEDDING_MODEL", "bge-m3"),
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
    ) -> dict:
        from providers import get_runtime_overrides, set_runtime_overrides
        cid = conn_id.strip().lower()
        url_key_map = {
            "matcha": ("MATCHA_BASE_URL", "MATCHA_API_KEY"),
            "openrouter": ("OPENROUTER_BASE_URL", "OPENROUTER_API_KEY"),
            "groq": (None, "GROQ_API_KEY"),
            "gemini": (None, "GOOGLE_API_KEY"),
            "custom": ("CUSTOM_BASE_URL", "CUSTOM_API_KEY"),
            "tavily": ("TAVILY_BASE_URL", "TAVILY_API_KEY"),
        }

        if cid in url_key_map:
            url_env, key_env = url_key_map[cid]
            updates = {}
            if url_env and url and url.strip():
                updates[url_env] = url.strip()
            if key_env and api_key is not None and api_key.strip() and "•" not in api_key:
                updates[key_env] = api_key.strip()
                os.environ[key_env] = api_key.strip()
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
            return self.get_settings_view()

        ext = get_extended_settings()
        custom_list = list(ext.get("custom_connections") or [])
        found = False
        for item in custom_list:
            if item.get("id") == cid:
                if name and name.strip():
                    item["name"] = name.strip()
                if url and url.strip():
                    item["url"] = url.strip()
                if default_model is not None:
                    item["default_model"] = default_model.strip()
                if api_key and api_key.strip() and "•" not in api_key:
                    item["api_key"] = api_key.strip()
                    if item.get("category") != "web_search":
                        set_runtime_overrides({"CUSTOM_API_KEY": api_key.strip()})
                found = True
                break
        if not found:
            raise ValueError(f"ไม่รู้จัก Connection: {cid}")
        save_extended_settings({"custom_connections": custom_list})
        return self.get_settings_view()

    def update_settings(self, payload: dict) -> dict:
        from providers import (
            EMBEDDING_PROVIDERS,
            LLM_PROVIDERS,
            embedding_id,
            get_runtime_overrides,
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

        llm_prov = str(payload.get("llm_provider", "groq")).lower()
        if llm_prov not in LLM_PROVIDERS:
            raise ValueError(f"ไม่รู้จัก LLM provider: {llm_prov}")
        emb_prov = str(payload.get("embedding_provider", "huggingface")).lower()
        if emb_prov not in EMBEDDING_PROVIDERS:
            raise ValueError(f"ไม่รู้จัก Embedding provider: {emb_prov}")

        dist = float(payload.get("kb_max_distance", _max_distance()))
        if not (0.05 <= dist <= 2.0):
            raise ValueError("KB_MAX_DISTANCE ต้องอยู่ระหว่าง 0.05 ถึง 2.0")

        ocr_prov = str(payload.get("ocr_provider", "tesseract")).lower()
        if ocr_prov not in ("tesseract", "openthai", "vision"):
            raise ValueError("ocr_provider ต้องเป็น tesseract, openthai หรือ vision")

        old_key = f"{embedding_id()}|{self.chunk_size}|{self.chunk_overlap}"

        env_map = {
            "LLM_PROVIDER": llm_prov,
            "GROQ_MODEL": payload.get("groq_model"),
            "GEMINI_MODEL": payload.get("gemini_model"),
            "MATCHA_MODEL": payload.get("matcha_model"),
            "OPENROUTER_MODEL": payload.get("openrouter_model"),
            "CUSTOM_BASE_URL": payload.get("custom_base_url"),
            "CUSTOM_MODEL": payload.get("custom_model"),
            "TEMPERATURE": payload.get("temperature", 0.1),
            "EMBEDDING_PROVIDER": emb_prov,
            "HF_EMBEDDING_MODEL": payload.get("hf_embedding_model"),
            "GEMINI_EMBEDDING_MODEL": payload.get("gemini_embedding_model"),
            "MATCHA_EMBEDDING_MODEL": payload.get("matcha_embedding_model"),
            "OPENROUTER_EMBEDDING_MODEL": payload.get("openrouter_embedding_model"),
            "CUSTOM_EMBEDDING_MODEL": payload.get("custom_embedding_model"),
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
        with self._lock:
            if self._client is not None and self._col is not None:
                try:
                    self._client.delete_collection(self._col.name)
                except Exception:
                    pass
            self._col = None
            self._emb = None

        with db() as c:
            try:
                c.execute("DELETE FROM kb_chunks_fts")
            except Exception:
                pass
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
            delete_doc_from_fts(doc_id)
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
