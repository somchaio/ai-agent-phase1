"""db.py - ฐานข้อมูลของหน้าเว็บ: ผู้ใช้ / การล็อกอิน / แชท / ข้อความ / ดัชนี Hybrid FTS5 / อีเมลแจ้งเตือน
(ประวัติที่ Agent ใช้คิดอยู่ใน memory.sqlite คนละส่วน ตารางนี้ไว้แสดงผลบนหน้าเว็บ)"""
import json
import logging
import os
import re
import smtplib
import sqlite3
from contextlib import contextmanager
from email.message import EmailMessage
from typing import Any

from providers import get_env

log = logging.getLogger("agent-api")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    username       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    first_name     TEXT DEFAULT '',
    last_name      TEXT DEFAULT '',
    password_hash  TEXT NOT NULL,
    is_admin       INTEGER NOT NULL DEFAULT 0,
    email          TEXT DEFAULT '',
    is_approved    INTEGER NOT NULL DEFAULT 1,
    approval_token TEXT,
    last_active    REAL DEFAULT 0,
    created_at     REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS login_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS chats (
    id         TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title      TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chats_user ON chats(user_id, updated_at DESC);
CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id    TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
    role       TEXT NOT NULL,
    content    TEXT NOT NULL,
    agent      TEXT,
    tools      TEXT,
    ask_web    INTEGER NOT NULL DEFAULT 0,
    sources    TEXT DEFAULT '[]',
    stopped    INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, id);
CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS documents (
    id              TEXT PRIMARY KEY,
    owner_id        INTEGER REFERENCES users(id) ON DELETE SET NULL,
    filename        TEXT NOT NULL,
    kind            TEXT NOT NULL DEFAULT 'file',
    source_url      TEXT,
    stored_path     TEXT,
    size_bytes      INTEGER NOT NULL DEFAULT 0,
    sha256          TEXT,
    status          TEXT NOT NULL,
    error           TEXT,
    note            TEXT,
    embedding_model TEXT,
    chunks          INTEGER NOT NULL DEFAULT 0,
    pages           INTEGER NOT NULL DEFAULT 0,
    ocr_pages       INTEGER NOT NULL DEFAULT 0,
    created_at      REAL NOT NULL,
    updated_at      REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_documents_sha ON documents(sha256);
"""

EXTENDED_META_DEFAULTS: dict[str, Any] = {
    "allow_registration": None,        # None = fallback ไปอ่าน get_env("ALLOW_REGISTRATION", "true")
    "kb_admin_only": None,             # None = fallback ไปอ่าน get_env("KB_UPLOAD_ADMIN_ONLY", "false")
    "require_admin_approval": True,    # ต้องให้ Admin อนุมัติก่อนเข้าใช้งาน
    "search_mode": "hybrid",           # "hybrid" | "vector" | "keyword"
    "hybrid_alpha": 0.65,              # สัดส่วนน้ำหนัก Vector (0.00 - 1.00)
    "auto_crawl_enabled": False,
    "auto_crawl_interval_hours": 24,
    "auto_crawl_last_run": None,
    "auto_crawl_next_run": None,
    "custom_connections": [],          # รายการ AI / API Gateway ที่ Admin เพิ่มเอง
    "smtp_host": "",
    "smtp_port": 587,
    "smtp_user": "",
    "smtp_pass": "",
    "smtp_from": "",
    "admin_notify_email": "",          # อีเมลหลักของ Admin สำหรับรับแจ้งเตือนผู้สมัครใหม่
}


def db_path() -> str:
    return get_env("APP_DB", "./data/app.sqlite")


@contextmanager
def db():
    """เปิดการเชื่อมต่อใหม่ต่อการใช้งาน: สำเร็จ = commit, error = rollback แล้วปิดเสมอ"""
    conn = sqlite3.connect(db_path(), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _init_fts_table(c: sqlite3.Connection) -> None:
    """สร้างตาราง SQLite FTS5 สำหรับค้นหาคำตรงตัวและรหัสเอกสารราชการ (เช่น ภก.2.1)"""
    try:
        c.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS kb_chunks_fts USING fts5(
                chunk_id UNINDEXED,
                doc_id UNINDEXED,
                filename,
                page UNINDEXED,
                source_url UNINDEXED,
                content,
                tokenize = 'trigram'
            )
            """
        )
    except sqlite3.OperationalError:
        try:
            c.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS kb_chunks_fts USING fts5(
                    chunk_id UNINDEXED,
                    doc_id UNINDEXED,
                    filename,
                    page UNINDEXED,
                    source_url UNINDEXED,
                    content,
                    tokenize = 'unicode61'
                )
                """
            )
        except sqlite3.OperationalError:
            pass


def init_fts_chunks_table(conn: sqlite3.Connection) -> None:
    """ฟังก์ชันเชื่อมต่อสำหรับเรียกจาก api.py ตอนเริ่มต้นเซิร์ฟเวอร์"""
    _init_fts_table(conn)
    conn.commit()


def _ensure_migrations(c: sqlite3.Connection) -> None:
    msg_cols = {r[1] for r in c.execute("PRAGMA table_info(messages)")}
    if msg_cols:
        if "ask_web" not in msg_cols:
            c.execute("ALTER TABLE messages ADD COLUMN ask_web INTEGER NOT NULL DEFAULT 0")
        if "sources" not in msg_cols:
            c.execute("ALTER TABLE messages ADD COLUMN sources TEXT DEFAULT '[]'")
        if "stopped" not in msg_cols:
            c.execute("ALTER TABLE messages ADD COLUMN stopped INTEGER NOT NULL DEFAULT 0")

    doc_cols = {r[1] for r in c.execute("PRAGMA table_info(documents)")}
    if doc_cols:
        if "note" not in doc_cols:
            c.execute("ALTER TABLE documents ADD COLUMN note TEXT")
        if "embedding_model" not in doc_cols:
            c.execute("ALTER TABLE documents ADD COLUMN embedding_model TEXT")

    user_cols = {r[1] for r in c.execute("PRAGMA table_info(users)")}
    if user_cols:
        if "first_name" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN first_name TEXT DEFAULT ''")
        if "last_name" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN last_name TEXT DEFAULT ''")
        if "email" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN email TEXT DEFAULT ''")
        if "last_active" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN last_active REAL DEFAULT 0")
        if "is_approved" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN is_approved INTEGER NOT NULL DEFAULT 1")
        if "approval_token" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN approval_token TEXT")
        try:
            c.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_unique "
                "ON users(LOWER(TRIM(email))) WHERE email IS NOT NULL AND TRIM(email) != ''"
            )
        except sqlite3.Error:
            # หากฐานข้อมูลเดิมมีอีเมลซ้ำอยู่ก่อนแล้ว ไม่ให้เซิร์ฟเวอร์ล้มตอนเปิด แต่ใช้ email_exists() บล็อกทุกรายการใหม่
            pass

    if doc_cols:
        _init_fts_table(c)


def ensure_phase2_columns() -> None:
    with db() as c:
        _ensure_migrations(c)


# คงชื่อเดิมไว้เผื่อเทสต์ใน test_ask_web.py เรียกใช้โดยตรง
def _ensure_ask_web_column(c) -> None:
    _ensure_migrations(c)


def init_db() -> None:
    path = db_path()
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    raw = sqlite3.connect(path)
    try:
        raw.execute("PRAGMA journal_mode=WAL")
        raw.executescript(SCHEMA)
        _ensure_migrations(raw)
        raw.commit()
    finally:
        raw.close()
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def email_exists(
    email: str,
    exclude_user_id: int | None = None,
    conn: sqlite3.Connection | None = None,
) -> bool:
    """ตรวจว่ามีอีเมลนี้อยู่ในระบบแล้วหรือไม่ (ทั้งที่อนุมัติแล้วและรออนุมัติ แบบไม่สนตัวพิมพ์เล็ก/ใหญ่)"""
    clean = (email or "").strip().lower()
    if not clean:
        return False

    def _check(c: sqlite3.Connection) -> bool:
        _ensure_migrations(c)
        if exclude_user_id is not None:
            row = c.execute(
                "SELECT 1 FROM users WHERE LOWER(TRIM(COALESCE(email, ''))) = ? AND id != ? LIMIT 1",
                (clean, int(exclude_user_id)),
            ).fetchone()
        else:
            row = c.execute(
                "SELECT 1 FROM users WHERE LOWER(TRIM(COALESCE(email, ''))) = ? LIMIT 1",
                (clean,),
            ).fetchone()
        return row is not None

    if conn is not None:
        return _check(conn)
    with db() as c:
        return _check(c)


# ---------------------------------------------------------------
# ตัวช่วยอ่าน/เขียนการตั้งค่าเสริมในตาราง app_meta
# ---------------------------------------------------------------
def get_extended_settings(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    def _read(c: sqlite3.Connection) -> dict[str, Any]:
        c.execute("CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT)")
        rows = c.execute("SELECT key, value FROM app_meta WHERE key LIKE 'ext_%'").fetchall()
        stored: dict[str, Any] = {}
        for r in rows:
            k = r["key"][4:] if isinstance(r, sqlite3.Row) else r[0][4:]
            raw_val = r["value"] if isinstance(r, sqlite3.Row) else r[1]
            try:
                stored[k] = json.loads(raw_val) if raw_val is not None else None
            except json.JSONDecodeError:
                stored[k] = raw_val

        env_allow_reg = (get_env("ALLOW_REGISTRATION", "true") or "true").strip().lower() == "true"
        env_kb_admin = (get_env("KB_UPLOAD_ADMIN_ONLY", "false") or "false").strip().lower() == "true"
        env_req_approval = (get_env("REQUIRE_ADMIN_APPROVAL", "true") or "true").strip().lower() == "true"

        allow_reg = stored.get("allow_registration")
        if allow_reg is None:
            allow_reg = env_allow_reg

        kb_admin = stored.get("kb_admin_only")
        if kb_admin is None:
            kb_admin = env_kb_admin

        req_approval = stored.get("require_admin_approval")
        if req_approval is None:
            req_approval = env_req_approval


        smtp_pass_val = str(stored.get("smtp_pass") or get_env("SMTP_PASS", "") or "")

        return {
            "allow_registration": bool(allow_reg),
            "kb_admin_only": bool(kb_admin),
            "require_admin_approval": bool(req_approval),
            "search_mode": str(stored.get("search_mode") or "hybrid"),
            "hybrid_alpha": float(stored.get("hybrid_alpha", 0.65)),
            "auto_crawl_enabled": bool(stored.get("auto_crawl_enabled", False)),
            "auto_crawl_interval_hours": int(stored.get("auto_crawl_interval_hours") or 24),
            "auto_crawl_last_run": stored.get("auto_crawl_last_run"),
            "auto_crawl_next_run": stored.get("auto_crawl_next_run"),
            "custom_connections": list(stored.get("custom_connections") or []),
            "smtp_host": str(stored.get("smtp_host") or get_env("SMTP_HOST", "") or ""),
            "smtp_port": int(stored.get("smtp_port") or get_env("SMTP_PORT", "587") or 587),
            "smtp_user": str(stored.get("smtp_user") or get_env("SMTP_USER", "") or ""),
            "smtp_pass": smtp_pass_val,
            "smtp_has_pass": bool(smtp_pass_val),
            "smtp_from": str(stored.get("smtp_from") or get_env("SMTP_FROM", "") or ""),
            "admin_notify_email": str(stored.get("admin_notify_email") or get_env("ADMIN_NOTIFY_EMAIL", "") or ""),
        }

    if conn is not None:
        return _read(conn)
    with db() as c:
        return _read(c)


def save_extended_settings(updates: dict[str, Any], conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    allowed_keys = set(EXTENDED_META_DEFAULTS.keys())

    def _write(c: sqlite3.Connection) -> dict[str, Any]:
        c.execute("CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT)")
        for k, v in updates.items():
            if k not in allowed_keys:
                continue
            if k == "smtp_pass" and isinstance(v, str) and "•" in v:
                continue
            c.execute(
                "INSERT INTO app_meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (f"ext_{k}", json.dumps(v, ensure_ascii=False)),
            )
        return get_extended_settings(c)

    if conn is not None:
        return _write(conn)
    with db() as c:
        return _write(c)


def get_admin_notification_emails(conn: sqlite3.Connection | None = None) -> list[str]:
    """รวบรวมรายชื่ออีเมลของ Admin ทั้งหมดสำหรับรับแจ้งเตือนเมื่อมีผู้สมัครใหม่"""
    def _collect(c: sqlite3.Connection) -> list[str]:
        _ensure_migrations(c)
        ext = get_extended_settings(c)
        emails: list[str] = []

        def _add(addr: str | None) -> None:
            if not addr:
                return
            for part in str(addr).split(","):
                clean = part.strip()
                if clean and "@" in clean and clean.lower() not in {e.lower() for e in emails}:
                    emails.append(clean)

        _add(ext.get("admin_notify_email"))
        for r in c.execute("SELECT email FROM users WHERE is_admin = 1 AND email IS NOT NULL AND TRIM(email) != ''").fetchall():
            _add(r["email"] if isinstance(r, sqlite3.Row) else r[0])

        # หากยังไม่มีอีเมลของ Admin คนใดตั้งไว้ ให้ส่งเข้าอีเมลผู้ส่งระบบ (From / SMTP User) แทน
        if not emails:
            _add(ext.get("smtp_from"))
            _add(ext.get("smtp_user"))
        return emails

    if conn is not None:
        return _collect(conn)
    with db() as c:
        return _collect(c)


def send_system_email(to_email: str, subject: str, body_text: str) -> tuple[bool, str]:
    """ส่งอีเมลแจ้งเตือนผ่าน SMTP (รองรับทั้ง SSL/TLS พอร์ต 465 และ STARTTLS พอร์ต 587 + Google App Password 16 หลัก)"""
    ext = get_extended_settings()
    smtp_host = (ext.get("smtp_host") or "").strip()
    smtp_port = int(ext.get("smtp_port") or 587)
    smtp_user = (ext.get("smtp_user") or "").strip()
    # ตัดช่องว่างใน Google App Password 16 หลักให้อัตโนมัติ (เช่น "abcd efgh ijkl mnop" -> "abcdefghijklmnop")
    raw_pass = (ext.get("smtp_pass") or "").strip()
    smtp_pass = re.sub(r"\s+", "", raw_pass) if "gmail.com" in smtp_host.lower() else raw_pass
    smtp_from = (ext.get("smtp_from") or smtp_user or "noreply@ai-agent.local").strip()

    if not to_email or "@" not in to_email:
        return False, "ไม่มีที่อยู่อีเมลผู้รับ"
    if not smtp_host:
        log.info("email_simulated", extra={"fields": {"to": to_email, "subject": subject}})
        return False, "ยังไม่ได้ตั้งค่าเซิร์ฟเวอร์อีเมล (SMTP Host)"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = smtp_from
    msg["To"] = to_email
    msg.set_content(body_text)

    try:
        if smtp_port == 465:
            with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=15) as server:
                server.ehlo()
                if smtp_user and smtp_pass:
                    server.login(smtp_user, smtp_pass)
                server.send_message(msg)
        else:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
                server.ehlo()
                if smtp_port in (587, 25):
                    server.starttls()
                    server.ehlo()
                if smtp_user and smtp_pass:
                    server.login(smtp_user, smtp_pass)
                server.send_message(msg)
        return True, "ส่งอีเมลสำเร็จ"
    except Exception as e:
        log.warning("email_send_failed", extra={"fields": {"to": to_email, "err": str(e)}})
        return False, str(e)


# ---------------------------------------------------------------
# ตัวช่วยดัชนี Keyword FTS5 และ Hybrid Search (Vector + BM25 RRF)
# ---------------------------------------------------------------
def index_chunks_to_fts(
    doc_id: str,
    filename: str,
    chunks: list[dict[str, Any]],
    source_url: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> None:
    """บันทึกชิ้นข้อความของเอกสารลง SQLite FTS5 ตอนอัปโหลดหรือ Crawl"""
    def _run(c: sqlite3.Connection) -> None:
        _init_fts_table(c)
        c.execute("DELETE FROM kb_chunks_fts WHERE doc_id = ?", (str(doc_id),))
        rows = [
            (
                str(ch.get("chunk_id") or f"{doc_id}:{idx}"),
                str(doc_id),
                filename,
                str(ch.get("page") or ""),
                source_url or "",
                str(ch.get("text") or ch.get("content") or ""),
            )
            for idx, ch in enumerate(chunks)
            if (ch.get("text") or ch.get("content"))
        ]
        if rows:
            c.executemany(
                "INSERT INTO kb_chunks_fts (chunk_id, doc_id, filename, page, source_url, content) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                rows,
            )

    if conn is not None:
        _run(conn)
    else:
        with db() as c:
            _run(c)


def delete_doc_from_fts(doc_id: str, conn: sqlite3.Connection | None = None) -> None:
    """ลบดัชนี FTS5 ของเอกสารเมื่อถูกลบออกจากคลังความรู้"""
    def _run(c: sqlite3.Connection) -> None:
        try:
            c.execute("DELETE FROM kb_chunks_fts WHERE doc_id = ?", (str(doc_id),))
        except sqlite3.OperationalError:
            pass

    if conn is not None:
        _run(conn)
    else:
        with db() as c:
            _run(c)


def keyword_search_fts(
    query: str,
    top_k: int = 8,
    conn: sqlite3.Connection | None = None,
) -> list[dict[str, Any]]:
    """ค้นหาคำสำคัญหรือรหัสเอกสารราชการ (เช่น ภก.2.1/2569) จาก SQLite FTS5"""
    clean_q = query.replace('"', " ").strip()
    if not clean_q:
        return []

    codes = re.findall(r"[A-Za-zก-๙]{1,6}[.\-/]\d+(?:[.\-/]\d+)*|\d+[./\-]\d+", clean_q)
    raw_parts = [p.strip() for p in re.split(r"\s+", clean_q) if p.strip()]
    terms: list[str] = []
    strip_chars = ".,;()[]'\""
    for t in codes + raw_parts:
        tc = t.strip(strip_chars)
        if tc and tc not in terms:
            terms.append(tc)

    long_terms = [t for t in terms if len(t) >= 3][:10]
    short_terms = [t for t in terms if 1 <= len(t) < 3][:4]

    def _query(c: sqlite3.Connection) -> list[dict[str, Any]]:
        try:
            _init_fts_table(c)
            found: list[dict[str, Any]] = []
            seen: set[str] = set()

            if long_terms:
                fts_expr = " OR ".join(f'"{t}"' for t in long_terms)
                cur = c.execute(
                    "SELECT chunk_id, doc_id, filename, page, source_url, content, "
                    "bm25(kb_chunks_fts) AS score "
                    "FROM kb_chunks_fts WHERE kb_chunks_fts MATCH ? "
                    "ORDER BY score ASC LIMIT ?",
                    (fts_expr, top_k),
                )
                for r in cur.fetchall():
                    cid = r["chunk_id"] if isinstance(r, sqlite3.Row) else r[0]
                    seen.add(cid)
                    page_raw = r["page"] if isinstance(r, sqlite3.Row) else r[3]
                    found.append(
                        {
                            "chunk_id": cid,
                            "doc_id": r["doc_id"] if isinstance(r, sqlite3.Row) else r[1],
                            "filename": r["filename"] if isinstance(r, sqlite3.Row) else r[2],
                            "page": int(page_raw) if str(page_raw).isdigit() else (page_raw or None),
                            "url": (r["source_url"] if isinstance(r, sqlite3.Row) else r[4]) or None,
                            "text": r["content"] if isinstance(r, sqlite3.Row) else r[5],
                            "kw_rank": len(found) + 1,
                        }
                    )

            if len(found) < top_k and short_terms:
                for st in short_terms:
                    cur = c.execute(
                        "SELECT chunk_id, doc_id, filename, page, source_url, content "
                        "FROM kb_chunks_fts WHERE content LIKE ? OR filename LIKE ? LIMIT ?",
                        (f"%{st}%", f"%{st}%", top_k - len(found)),
                    )
                    for r in cur.fetchall():
                        cid = r["chunk_id"] if isinstance(r, sqlite3.Row) else r[0]
                        if cid in seen:
                            continue
                        seen.add(cid)
                        page_raw = r["page"] if isinstance(r, sqlite3.Row) else r[3]
                        found.append(
                            {
                                "chunk_id": cid,
                                "doc_id": r["doc_id"] if isinstance(r, sqlite3.Row) else r[1],
                                "filename": r["filename"] if isinstance(r, sqlite3.Row) else r[2],
                                "page": int(page_raw) if str(page_raw).isdigit() else (page_raw or None),
                                "url": (r["source_url"] if isinstance(r, sqlite3.Row) else r[4]) or None,
                                "text": r["content"] if isinstance(r, sqlite3.Row) else r[5],
                                "kw_rank": len(found) + 1,
                            }
                        )
            return found
        except sqlite3.OperationalError:
            return []

    if conn is not None:
        return _query(conn)
    with db() as c:
        return _query(c)


def hybrid_merge_results(
    vector_hits: list[dict[str, Any]],
    keyword_hits: list[dict[str, Any]],
    top_k: int = 5,
    search_mode: str = "hybrid",
    hybrid_alpha: float = 0.65,
) -> list[dict[str, Any]]:
    """รวมผลค้นหาจาก ChromaDB (Vector) และ SQLite FTS5 (Keyword BM25) ด้วย Reciprocal Rank Fusion (RRF)"""
    rrf_k = 60
    merged: dict[str, dict[str, Any]] = {}

    if search_mode in ("vector", "hybrid"):
        for rank_idx, item in enumerate(vector_hits, start=1):
            cid = str(item.get("chunk_id") or f"vec:{rank_idx}:{hash(item.get('text', ''))}")
            merged[cid] = {
                "chunk_id": cid,
                "filename": item.get("filename") or item.get("source") or "เอกสาร",
                "page": item.get("page"),
                "url": item.get("source_url") or item.get("url"),
                "text": item.get("text") or item.get("content") or "",
                "vec_score": 1.0 / (rrf_k + rank_idx),
                "kw_score": 0.0,
            }

    if search_mode in ("keyword", "hybrid"):
        for rank_idx, item in enumerate(keyword_hits, start=1):
            cid = str(item.get("chunk_id") or f"kw:{rank_idx}")
            kw_rank = int(item.get("kw_rank") or rank_idx)
            kw_score = 1.0 / (rrf_k + kw_rank)
            if cid in merged:
                merged[cid]["kw_score"] = kw_score
            else:
                txt_sig = (item.get("text") or "")[:120].strip()
                dup_cid = next(
                    (k for k, v in merged.items() if txt_sig and v["text"][:120].strip() == txt_sig),
                    None,
                )
                if dup_cid:
                    merged[dup_cid]["kw_score"] = max(merged[dup_cid]["kw_score"], kw_score)
                else:
                    merged[cid] = {
                        "chunk_id": cid,
                        "filename": item.get("filename") or "เอกสาร",
                        "page": item.get("page"),
                        "url": item.get("url"),
                        "text": item.get("text") or "",
                        "vec_score": 0.0,
                        "kw_score": kw_score,
                    }

    alpha = max(0.0, min(1.0, float(hybrid_alpha)))
    if search_mode == "vector":
        alpha = 1.0
    elif search_mode == "keyword":
        alpha = 0.0

    scored = list(merged.values())
    for entry in scored:
        entry["final_score"] = (alpha * entry["vec_score"]) + ((1.0 - alpha) * entry["kw_score"])
    scored.sort(key=lambda x: x["final_score"], reverse=True)
    return scored[:top_k]


