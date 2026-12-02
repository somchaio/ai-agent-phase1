"""db.py - ฐานข้อมูลของหน้าเว็บ: ผู้ใช้ / การล็อกอิน / แชท / ข้อความ / ดัชนี Hybrid FTS5 / อีเมลแจ้งเตือน
(ประวัติที่ Agent ใช้คิดอยู่ใน memory.sqlite คนละส่วน ตารางนี้ไว้แสดงผลบนหน้าเว็บ)"""
import json
import logging
import os
import re
import smtplib
import sqlite3
import time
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
    role           TEXT NOT NULL DEFAULT 'user',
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
    stopped       INTEGER NOT NULL DEFAULT 0,
    rating        INTEGER NOT NULL DEFAULT 0,
    feedback_note TEXT DEFAULT '',
    qa_status     TEXT NOT NULL DEFAULT 'pending',
    created_at    REAL NOT NULL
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
    ocr_model       TEXT,
    ocr_ms          INTEGER NOT NULL DEFAULT 0,
    embed_ms        INTEGER NOT NULL DEFAULT 0,
    total_ms        INTEGER NOT NULL DEFAULT 0,
    chunks          INTEGER NOT NULL DEFAULT 0,
    pages           INTEGER NOT NULL DEFAULT 0,
    ocr_pages       INTEGER NOT NULL DEFAULT 0,
    created_at      REAL NOT NULL,
    updated_at      REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_documents_sha ON documents(sha256);
CREATE TABLE IF NOT EXISTS api_connections (
    id             TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    category       TEXT NOT NULL DEFAULT 'llm',
    url            TEXT NOT NULL DEFAULT '',
    api_key        TEXT NOT NULL DEFAULT '',
    api_type       TEXT NOT NULL DEFAULT 'OpenAI-Compatible Gateway',
    default_model  TEXT NOT NULL DEFAULT '',
    auth_header    TEXT NOT NULL DEFAULT '',
    resource_id    TEXT NOT NULL DEFAULT '',
    sort_order     INTEGER NOT NULL DEFAULT 100,
    updated_at     REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS crawl_registry (
    url             TEXT PRIMARY KEY,
    etag            TEXT NOT NULL DEFAULT '',
    last_modified   TEXT NOT NULL DEFAULT '',
    content_sha256  TEXT NOT NULL DEFAULT '',
    doc_id          TEXT NOT NULL DEFAULT '',
    kind            TEXT NOT NULL DEFAULT 'page',
    source_page     TEXT NOT NULL DEFAULT '',
    last_crawled_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_crawl_reg_doc ON crawl_registry(doc_id);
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


VALID_USER_ROLES = ("admin", "editor", "user")


def normalize_user_role(role: str | None = None, is_admin: bool | int | None = None) -> str:
    """แปลงค่าบทบาทผู้ใช้ให้เป็นมาตรฐาน ('admin' | 'editor' | 'user') โดยสอดคล้องกับ is_admin เสมอ"""
    if role is not None:
        r = str(role).strip().lower()
        if r in VALID_USER_ROLES:
            return r
    if is_admin:
        return "admin"
    return "user"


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


def _ensure_api_connections_table(c: sqlite3.Connection) -> None:
    c.execute(
        """CREATE TABLE IF NOT EXISTS api_connections (
            id             TEXT PRIMARY KEY,
            name           TEXT NOT NULL,
            category       TEXT NOT NULL DEFAULT 'llm',
            url            TEXT NOT NULL DEFAULT '',
            api_key        TEXT NOT NULL DEFAULT '',
            api_type       TEXT NOT NULL DEFAULT 'OpenAI-Compatible Gateway',
            default_model  TEXT NOT NULL DEFAULT '',
            auth_header    TEXT NOT NULL DEFAULT '',
            resource_id    TEXT NOT NULL DEFAULT '',
            sort_order     INTEGER NOT NULL DEFAULT 100,
            updated_at     REAL NOT NULL
        )"""
    )
    c.execute(
        """CREATE TABLE IF NOT EXISTS crawl_registry (
            url             TEXT PRIMARY KEY,
            etag            TEXT NOT NULL DEFAULT '',
            last_modified   TEXT NOT NULL DEFAULT '',
            content_sha256  TEXT NOT NULL DEFAULT '',
            doc_id          TEXT NOT NULL DEFAULT '',
            kind            TEXT NOT NULL DEFAULT 'page',
            source_page     TEXT NOT NULL DEFAULT '',
            last_crawled_at REAL NOT NULL
        )"""
    )
    c.execute("CREATE INDEX IF NOT EXISTS idx_crawl_reg_doc ON crawl_registry(doc_id)")

def _ensure_migrations(c: sqlite3.Connection) -> None:
    msg_cols = {r[1] for r in c.execute("PRAGMA table_info(messages)")}
    if msg_cols:
        if "ask_web" not in msg_cols:
            c.execute("ALTER TABLE messages ADD COLUMN ask_web INTEGER NOT NULL DEFAULT 0")
        if "sources" not in msg_cols:
            c.execute("ALTER TABLE messages ADD COLUMN sources TEXT DEFAULT '[]'")
        if "stopped" not in msg_cols:
            c.execute("ALTER TABLE messages ADD COLUMN stopped INTEGER NOT NULL DEFAULT 0")
        if "rating" not in msg_cols:
            c.execute("ALTER TABLE messages ADD COLUMN rating INTEGER NOT NULL DEFAULT 0")
        if "feedback_note" not in msg_cols:
            c.execute("ALTER TABLE messages ADD COLUMN feedback_note TEXT DEFAULT ''")
        if "qa_status" not in msg_cols:
            c.execute("ALTER TABLE messages ADD COLUMN qa_status TEXT NOT NULL DEFAULT 'pending'")

    doc_cols = {r[1] for r in c.execute("PRAGMA table_info(documents)")}
    if doc_cols:
        if "note" not in doc_cols:
            c.execute("ALTER TABLE documents ADD COLUMN note TEXT")
        if "embedding_model" not in doc_cols:
            c.execute("ALTER TABLE documents ADD COLUMN embedding_model TEXT")
        if "ocr_model" not in doc_cols:
            c.execute("ALTER TABLE documents ADD COLUMN ocr_model TEXT")
        if "ocr_ms" not in doc_cols:
            c.execute("ALTER TABLE documents ADD COLUMN ocr_ms INTEGER NOT NULL DEFAULT 0")
        if "embed_ms" not in doc_cols:
            c.execute("ALTER TABLE documents ADD COLUMN embed_ms INTEGER NOT NULL DEFAULT 0")
        if "total_ms" not in doc_cols:
            c.execute("ALTER TABLE documents ADD COLUMN total_ms INTEGER NOT NULL DEFAULT 0")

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
        if "role" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'")
            c.execute("UPDATE users SET role = 'admin' WHERE is_admin = 1")
        else:
            # รักษาความสอดคล้องของข้อมูลเดิมหาก is_admin = 1 แต่ role ยังเป็นค่าเริ่มต้น 'user'
            c.execute("UPDATE users SET role = 'admin' WHERE is_admin = 1 AND role = 'user'")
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
    _ensure_api_connections_table(c)
    c.execute(
        """CREATE TABLE IF NOT EXISTS crawl_registry (
            url             TEXT PRIMARY KEY,
            etag            TEXT NOT NULL DEFAULT '',
            last_modified   TEXT NOT NULL DEFAULT '',
            content_sha256  TEXT NOT NULL DEFAULT '',
            doc_id          TEXT NOT NULL DEFAULT '',
            kind            TEXT NOT NULL DEFAULT 'page',
            source_page     TEXT NOT NULL DEFAULT '',
            last_crawled_at REAL NOT NULL
        )"""
    )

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

        allow_reg = stored.get("allow_registration")
        if allow_reg is None:
            allow_reg = env_allow_reg

        kb_admin = stored.get("kb_admin_only")
        if kb_admin is None:
            kb_admin = env_kb_admin

        env_req_approval = (get_env("REQUIRE_ADMIN_APPROVAL", "true") or "true").strip().lower() == "true"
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
        for r in c.execute("SELECT email FROM users WHERE (is_admin = 1 OR role = 'admin') AND email IS NOT NULL AND TRIM(email) != ''").fetchall():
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



_BROKEN_AM_REPLACEMENTS = (
    ("ส่วนขำย", "ส่วนขาย"),
    ("งานขำย", "งานขาย"),
    ("งำนขำย", "งานขาย"),
    ("พนักงานขำย", "พนักงานขาย"),
    ("พนักงำน", "พนักงาน"),
    ("บริกำร", "บริการ"),
    ("ลูกค้ำ", "ลูกค้า"),
    ("สุรำษฎร์", "สุราษฎร์"),
    ("ธำนี", "ธานี"),
    ("สำนักงำน", "สำนักงาน"),
    ("ฝ่ำย", "ฝ่าย"),
    ("ภำค", "ภาค"),
    ("รำยละเอียด", "รายละเอียด"),
    ("รำยชื่อ", "รายชื่อ"),
    ("รำยกำร", "รายการ"),
    ("รำยงำน", "รายงาน"),
    ("แนบท้ำย", "แนบท้าย"),
    ("โทรคมนำคม", "โทรคมนาคม"),
    ("แห่งชำติ", "แห่งชาติ"),
    ("โครงกำร", "โครงการ"),
    ("ร่วมใจจำก", "ร่วมใจจาก"),
    ("จำกองค์กร", "จากองค์กร"),
    ("ปฏิบัติกำร", "ปฏิบัติการ"),
    ("บริหำร", "บริหาร"),
    ("ชำงเทคนิค", "ช่างเทคนิค"),
    ("ช่ำงเทคนิค", "ช่างเทคนิค"),
    ("นำยช่ำง", "นายช่าง"),
    ("นำยชำง", "นายช่าง"),
    ("นำงสำว", "นางสาว"),
    ("เจ้ำหน้ำที่", "เจ้าหน้าที่"),
    ("หัวหน้ำ", "หัวหน้า"),
    ("ผู้อำนวยกำร", "ผู้อำนวยการ"),
    ("ผู้จัดกำร", "ผู้จัดการ"),
    ("มหำสำรคำม", "มหาสารคาม"),
    ("นครรำชสีมำ", "นครราชสีมา"),
    ("นครศรีธรรมรำช", "นครศรีธรรมราช"),
    ("อุบลรำชธำนี", "อุบลราชธานี"),
    ("อุดรธำนี", "อุดรธานี"),
    ("ปทุมธำนี", "ปทุมธานี"),
    ("อุทัยธำนี", "อุทัยธานี"),
    ("เชียงรำย", "เชียงราย"),
    ("ลำปำง", "ลำปาง"),
    ("กำญจนบุรี", "กาญจนบุรี"),
    ("รำชบุรี", "ราชบุรี"),
    ("สมุทรปรำกำร", "สมุทรปราการ"),
    ("สมุทรสำคร", "สมุทรสาคร"),
    ("สมุทรสงครำม", "สมุทรสงคราม"),
    ("นรำธิวำส", "นราธิวาส"),
    ("ปัตตำนี", "ปัตตานี"),
    ("ปรำจีนบุรี", "ปราจีนบุรี"),
    ("ฉะเชิงเทรำ", "ฉะเชิงเทรา"),
    ("ตรำด", "ตราด"),
    ("นครนำยก", "นครนายก"),
    ("อยุธยำ", "อยุธยา"),
    ("อ่ำงทอง", "อ่างทอง"),
    ("ชัยนำท", "ชัยนาท"),
    ("หนองคำย", "หนองคาย"),
    ("บึงกำฬ", "บึงกาฬ"),
    ("มุกดำหำร", "มุกดาหาร"),
    ("กำฬสินธุ์", "กาฬสินธุ์"),
    ("อำนำจเจริญ", "อำนาจเจริญ"),
    ("สงขลำ", "สงขลา"),
    ("พังงำ", "พังงา"),
    ("ยะลำ", "ยะลา"),
)


def normalize_broken_thai_pdf_text(text: str) -> str:
    """แก้ปัญหาฟอนต์ PDF ภาษาไทยรุ่นเก่า (เช่น TH Sarabun Bold CMap เพี้ยน) ที่แปลงสระ 'า' เป็น 'ำ'"""
    if not text or "\u0E33" not in text:
        return text
    out = text
    for bad, good in _BROKEN_AM_REPLACEMENTS:
        if bad in out:
            out = out.replace(bad, good)
    # แก้กรณี วรรณยุกต์ + ำ + ตัวสะกด (เช่น ฝ่ำย -> ฝ่าย, ช่ำง -> ช่าง, ท้ำย -> ท้าย, บ้ำน -> บ้าน)
    out = re.sub(r"([\u0E48-\u0E4B])\u0E33(?=[ยรลนงกดบว])", r"\1า", out)
    return out


_THAI_STOP_WORDS = {
    "มี", "กี่", "คน", "ราย", "อะไร", "บ้าง", "ใคร", "ไหน", "ที่ไหน", "เท่าไหร่", "เท่าใด",
    "อย่างไร", "ยังไง", "ไหม", "ไม๊", "มัย", "หรือ", "ครับ", "ค่ะ", "คะ", "ของ", "ใน", "และ",
    "จาก", "ทั้งหมด", "สรุป", "แสดง", "ขอ", "ช่วย", "เข้าร่วม", "โครงการ", "ผู้เข้าร่วม",
}


def keyword_search_fts(
    query: str,
    top_k: int = 8,
    conn: sqlite3.Connection | None = None,
) -> list[dict[str, Any]]:
    """ค้นหาคำสำคัญ ชื่อคน จังหวัด (รวมคำย่อมี ฯ เช่น สุราษฯ) และรหัสเอกสารราชการจาก SQLite FTS5
    พร้อมรองรับฟอนต์ PDF ที่สระ 'า' เพี้ยนเป็น 'ำ' และดึง Chunk ต่อเนื่องถัดไปให้อัตโนมัติ"""
    clean_q = normalize_broken_thai_pdf_text(query.replace('"', " ").strip())
    if not clean_q:
        return []

    codes = re.findall(r"[A-Za-zก-๙]{1,6}[.\-/]\d+(?:[.\-/]\d+)*|\d+[./\-]\d+", clean_q)
    raw_parts = [p.strip() for p in re.split(r"\s+", clean_q) if p.strip()]
    terms: list[str] = []
    strip_chars = ".,;()[]'\"ฯ?!/\\"
    for t in codes + raw_parts:
        tc = t.strip(strip_chars)
        # หากผู้ใช้พิมพ์ติดกัน เช่น "สุราษฯมีผู้เข้าร่วม" ให้แยกตรงเครื่องหมาย ฯ ด้วย
        sub_parts = [sp.strip(strip_chars) for sp in tc.split("ฯ") if sp.strip(strip_chars)] if "ฯ" in tc else [tc]
        for sp in sub_parts:
            if sp and sp not in _THAI_STOP_WORDS and sp not in terms:
                terms.append(sp)

    long_terms = [t for t in terms if len(t) >= 3][:10]
    short_terms = [t for t in terms if 1 <= len(t) < 3][:4]

    # สร้างคำค้นเผื่อกรณีเอกสารเก่าใน DB มีฟอนต์ PDF สระ 'า' เพี้ยนเป็น 'ำ' (เช่น สุราษ -> สุรำษ)
    fts_variants: list[str] = []
    for t in long_terms:
        if t not in fts_variants:
            fts_variants.append(t)
        if "า" in t:
            am_var = t.replace("า", "\u0e33")
            if am_var not in fts_variants:
                fts_variants.append(am_var)

    def _query(c: sqlite3.Connection) -> list[dict[str, Any]]:
        try:
            _init_fts_table(c)
            found: list[dict[str, Any]] = []
            seen: set[str] = set()

            def _append_row(r, is_continuation: bool = False):
                cid = r["chunk_id"] if isinstance(r, sqlite3.Row) else r[0]
                if cid in seen:
                    return
                seen.add(cid)
                doc_id_val = r["doc_id"] if isinstance(r, sqlite3.Row) else r[1]
                fname_val = r["filename"] if isinstance(r, sqlite3.Row) else r[2]
                page_raw = r["page"] if isinstance(r, sqlite3.Row) else r[3]
                surl_val = (r["source_url"] if isinstance(r, sqlite3.Row) else r[4]) or None
                raw_txt = r["content"] if isinstance(r, sqlite3.Row) else r[5]
                norm_txt = normalize_broken_thai_pdf_text(raw_txt or "")
                found.append(
                    {
                        "chunk_id": cid,
                        "doc_id": doc_id_val,
                        "filename": fname_val,
                        "page": int(page_raw) if str(page_raw).isdigit() else (page_raw or None),
                        "url": surl_val,
                        "text": norm_txt,
                        "kw_rank": len(found) + 1 + (2 if is_continuation else 0),
                    }
                )

            if fts_variants:
                fts_expr = " OR ".join(f'"{t}"' for t in fts_variants)
                cur = c.execute(
                    "SELECT chunk_id, doc_id, filename, page, source_url, content, "
                    "bm25(kb_chunks_fts) AS score "
                    "FROM kb_chunks_fts WHERE kb_chunks_fts MATCH ? "
                    "ORDER BY score ASC LIMIT ?",
                    (fts_expr, top_k),
                )
                primary_rows = cur.fetchall()
                for r in primary_rows:
                    _append_row(r, is_continuation=False)
                    # ดึง Chunk ถัดไปติดกันมาด้วย 1 ชิ้น เผื่อตารางรายชื่อ/หัวข้อสังกัดข้ามหน้ากระดาษ (เช่น หน้า 22 ต่อหน้า 23)
                    cid = r["chunk_id"] if isinstance(r, sqlite3.Row) else r[0]
                    if ":" in str(cid) and len(found) < top_k + 2:
                        d_prefix, idx_str = str(cid).rsplit(":", 1)
                        if idx_str.isdigit():
                            next_cid = f"{d_prefix}:{int(idx_str) + 1}"
                            if next_cid not in seen:
                                next_row = c.execute(
                                    "SELECT chunk_id, doc_id, filename, page, source_url, content "
                                    "FROM kb_chunks_fts WHERE chunk_id = ? LIMIT 1",
                                    (next_cid,),
                                ).fetchone()
                                if next_row:
                                    _append_row(next_row, is_continuation=True)

            if len(found) < top_k and short_terms:
                for st in short_terms:
                    cur = c.execute(
                        "SELECT chunk_id, doc_id, filename, page, source_url, content "
                        "FROM kb_chunks_fts WHERE content LIKE ? OR filename LIKE ? LIMIT ?",
                        (f"%{st}%", f"%{st}%", top_k - len(found)),
                    )
                    for r in cur.fetchall():
                        _append_row(r, is_continuation=False)
            return found[: max(top_k, 8)]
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

# ---------- Column Semantic Descriptions (Data Dictionary) ----------
def _ensure_col_desc_tables(c) -> None:
    c.execute(
        """CREATE TABLE IF NOT EXISTS table_column_descriptions (
            table_name TEXT NOT NULL,
            col_name TEXT NOT NULL,
            description TEXT NOT NULL,
            updated_at REAL NOT NULL,
            PRIMARY KEY (table_name, col_name)
        )"""
    )
    c.execute(
        """CREATE TABLE IF NOT EXISTS pending_excel_dicts (
            stored_path TEXT NOT NULL,
            col_name TEXT NOT NULL,
            description TEXT NOT NULL,
            PRIMARY KEY (stored_path, col_name)
        )"""
    )


def get_table_column_descriptions(table_name: str | None = None) -> dict:
    with db() as c:
        _ensure_col_desc_tables(c)
        if table_name:
            rows = c.execute(
                "SELECT col_name, description FROM table_column_descriptions WHERE table_name = ?",
                (table_name,),
            ).fetchall()
            return {r["col_name"]: r["description"] for r in rows if r["description"].strip()}
        rows = c.execute(
            "SELECT table_name, col_name, description FROM table_column_descriptions"
        ).fetchall()
        out: dict[str, dict[str, str]] = {}
        for r in rows:
            if r["description"].strip():
                out.setdefault(r["table_name"], {})[r["col_name"]] = r["description"]
        return out


def set_table_column_descriptions(table_name: str, descriptions: dict[str, str]) -> None:
    now = time.time()
    with db() as c:
        _ensure_col_desc_tables(c)
        c.execute("DELETE FROM table_column_descriptions WHERE table_name = ?", (table_name,))
        for col_name, desc in (descriptions or {}).items():
            clean_col = str(col_name or "").strip()
            clean_desc = str(desc or "").strip()
            if clean_col and clean_desc:
                c.execute(
                    "INSERT INTO table_column_descriptions (table_name, col_name, description, updated_at) "
                    "VALUES (?, ?, ?, ?)",
                    (table_name, clean_col, clean_desc, now),
                )


def save_pending_excel_dict(stored_path: str, mapping: dict[str, str]) -> None:
    if not stored_path or not mapping:
        return
    with db() as c:
        _ensure_col_desc_tables(c)
        c.execute("DELETE FROM pending_excel_dicts WHERE stored_path = ?", (stored_path,))
        for k, v in mapping.items():
            if str(k).strip() and str(v).strip():
                c.execute(
                    "INSERT INTO pending_excel_dicts (stored_path, col_name, description) VALUES (?, ?, ?)",
                    (stored_path, str(k).strip(), str(v).strip()),
                )


def pop_pending_excel_dict(stored_path: str) -> dict[str, str]:
    if not stored_path:
        return {}
    with db() as c:
        _ensure_col_desc_tables(c)
        rows = c.execute(
            "SELECT col_name, description FROM pending_excel_dicts WHERE stored_path = ?",
            (stored_path,),
        ).fetchall()
        c.execute("DELETE FROM pending_excel_dicts WHERE stored_path = ?", (stored_path,))
        return {r["col_name"]: r["description"] for r in rows}

# ---------- Branding (ชื่อระบบ/โลโก้) & User Avatar ----------
def ensure_branding_and_avatar_schema() -> None:
    with db() as c:
        cols = {r["name"] for r in c.execute("PRAGMA table_info(users)").fetchall()}
        if "avatar_url" not in cols:
            c.execute("ALTER TABLE users ADD COLUMN avatar_url TEXT DEFAULT ''")


def get_branding_config() -> dict:
    with db() as c:
        row = c.execute("SELECT value FROM app_meta WHERE key = 'branding_config'").fetchone()
    if row and row["value"]:
        try:
            data = json.loads(row["value"])
            return {
                "app_name": str(data.get("app_name") or "AI Agent").strip() or "AI Agent",
                "app_icon": str(data.get("app_icon") or "✦").strip(),
            }
        except Exception:
            pass
    return {"app_name": "AI Agent", "app_icon": "✦"}


def save_branding_config(app_name: str, app_icon: str) -> dict:
    clean_name = (app_name or "").strip()[:60] or "AI Agent"
    clean_icon = (app_icon or "").strip()
    if len(clean_icon) > 150_000:
        raise ValueError("ไฟล์รูปไอคอนมีขนาดใหญ่เกินกำหนด")
    payload = {"app_name": clean_name, "app_icon": clean_icon}
    with db() as c:
        c.execute(
            "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('branding_config', ?)",
            (json.dumps(payload, ensure_ascii=False),),
        )
    return payload


# ---------- Sprint 3: Dynamic API Connections (ตาราง api_connections ในฐานข้อมูล เพิ่ม/แก้ไข/ลบได้ทุกตัว) ----------
def mask_secret_key(val: str | None) -> str:
    if not val:
        return ""
    s = str(val).strip()
    if len(s) < 6:
        return "•" * len(s)
    return s[:4] + "•" * 16 + s[-3:]


def ensure_seeded_api_connections(conn: sqlite3.Connection | None = None) -> None:
    """Seed รายการเชื่อมต่อเริ่มต้นจาก .env และ ext_custom_connections เดิมลงตาราง api_connections เพียงครั้งเดียว
    หลังจาก Seed แล้ว Admin สามารถแก้ไขหรือลบออกได้ทุกรายการโดยไม่เด้งกลับมาอีก"""
    def _seed(c: sqlite3.Connection) -> None:
        _ensure_api_connections_table(c)
        c.execute("CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT)")
        already = c.execute("SELECT value FROM app_meta WHERE key = 'api_connections_seeded_v1'").fetchone()
        if already:
            return

        now = time.time()
        initial_rows = [
            # 1) หมวด LLM
            (
                "matcha",
                "Matcha (NT AI Gateway)",
                "llm",
                get_env("MATCHA_BASE_URL", "https://aigateway.ntictsolution.com/v1") or "https://aigateway.ntictsolution.com/v1",
                get_env("MATCHA_API_KEY", "") or "",
                "Chat Completions / Vision OCR",
                get_env("MATCHA_MODEL", "gpt-4o-mini") or "gpt-4o-mini",
                "Authorization",
                "",
                10,
                now,
            ),
            (
                "openrouter",
                "OpenRouter API",
                "llm",
                get_env("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1") or "https://openrouter.ai/api/v1",
                get_env("OPENROUTER_API_KEY", "") or "",
                "Chat Completions",
                get_env("OPENROUTER_MODEL", "openai/gpt-4o-mini") or "openai/gpt-4o-mini",
                "Authorization",
                "",
                20,
                now,
            ),
            (
                "groq",
                "Groq Cloud API",
                "llm",
                "https://api.groq.com/openai/v1",
                get_env("GROQ_API_KEY", "") or "",
                "Chat Completions",
                get_env("GROQ_MODEL", "openai/gpt-oss-20b") or "openai/gpt-oss-20b",
                "Authorization",
                "",
                30,
                now,
            ),
            (
                "gemini",
                "Google Gemini API",
                "llm",
                "https://generativelanguage.googleapis.com",
                get_env("GOOGLE_API_KEY", "") or "",
                "Google Generative AI",
                get_env("GEMINI_MODEL", "gemini-2.5-flash") or "gemini-2.5-flash",
                "",
                "",
                40,
                now,
            ),
            (
                "custom",
                "Custom / Ollama API Gateway",
                "llm",
                get_env("CUSTOM_BASE_URL", "http://localhost:11434/v1") or "http://localhost:11434/v1",
                get_env("CUSTOM_API_KEY", "") or "",
                "OpenAI-Compatible",
                get_env("CUSTOM_MODEL", "gpt-4o-mini") or "gpt-4o-mini",
                "Authorization",
                "",
                50,
                now,
            ),
            # 2) หมวด Embedding
            (
                "emb_huggingface",
                "HuggingFace Multilingual (Local CPU)",
                "embedding",
                "local://sentence-transformers",
                "",
                "Local Sentence-Transformers (No API Key)",
                get_env("HF_EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
                or "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
                "",
                "",
                110,
                now,
            ),
            (
                "emb_matcha",
                "Matcha Embedding Gateway",
                "embedding",
                get_env("MATCHA_BASE_URL", "https://aigateway.ntictsolution.com/v1") or "https://aigateway.ntictsolution.com/v1",
                get_env("MATCHA_API_KEY", "") or "",
                "OpenAI-Compatible Embeddings (/embeddings)",
                get_env("MATCHA_EMBEDDING_MODEL", "Qwen3-Embedding-4B") or "Qwen3-Embedding-4B",
                "Authorization",
                "",
                120,
                now,
            ),
            (
                "emb_openrouter",
                "OpenRouter Embedding Gateway",
                "embedding",
                get_env("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1") or "https://openrouter.ai/api/v1",
                get_env("OPENROUTER_API_KEY", "") or "",
                "OpenAI-Compatible Embeddings (/embeddings)",
                get_env("OPENROUTER_EMBEDDING_MODEL", "openai/text-embedding-3-small") or "openai/text-embedding-3-small",
                "Authorization",
                "",
                130,
                now,
            ),
            (
                "emb_gemini",
                "Google Gemini Embeddings",
                "embedding",
                "https://generativelanguage.googleapis.com",
                get_env("GOOGLE_API_KEY", "") or "",
                "Google Embeddings API",
                get_env("GEMINI_EMBEDDING_MODEL", "models/gemini-embedding-001") or "models/gemini-embedding-001",
                "",
                "",
                140,
                now,
            ),
            (
                "emb_custom",
                "Custom / Ollama Embedding Gateway",
                "embedding",
                get_env("CUSTOM_BASE_URL", "http://localhost:11434/v1") or "http://localhost:11434/v1",
                get_env("CUSTOM_API_KEY", "") or "",
                "OpenAI-Compatible Embeddings (/embeddings)",
                get_env("CUSTOM_EMBEDDING_MODEL", "bge-m3") or "bge-m3",
                "Authorization",
                "",
                150,
                now,
            ),
            # 3) หมวด Web Search
            (
                "tavily",
                "Tavily Web Search & Crawling API",
                "web_search",
                get_env("TAVILY_BASE_URL", "https://api.tavily.com") or "https://api.tavily.com",
                get_env("TAVILY_API_KEY", "") or "",
                "Web Search / Crawling",
                "",
                "Authorization",
                "",
                210,
                now,
            ),
            # 4) หมวด Data API
            (
                "datagoth",
                "Data.go.th (ศูนย์กลางข้อมูลเปิดภาครัฐ CKAN API)",
                "data_api",
                get_env("DATAGOTH_BASE_URL", "https://opend.data.go.th/get-ckan/datastore_search")
                or "https://opend.data.go.th/get-ckan/datastore_search",
                get_env("DATAGOTH_API_KEY", "") or "",
                "GET Request (Header: api-key)",
                "",
                "api-key",
                get_env("DATAGOTH_RESOURCE_ID", "") or "",
                310,
                now,
            ),
        ]

        c.executemany(
            """INSERT OR IGNORE INTO api_connections
               (id, name, category, url, api_key, api_type, default_model, auth_header, resource_id, sort_order, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            initial_rows,
        )

        # ย้ายรายการ Custom Connections เดิมที่เคยอยู่ใน app_meta (ext_custom_connections) เข้ามารวมในตารางเดียวกัน
        ext = get_extended_settings(c)
        for idx, cg in enumerate(ext.get("custom_connections") or [], start=1):
            cid = str(cg.get("id") or "").strip()
            if not cid:
                continue
            c.execute(
                """INSERT OR IGNORE INTO api_connections
                   (id, name, category, url, api_key, api_type, default_model, auth_header, resource_id, sort_order, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    cid,
                    str(cg.get("name") or cid).strip(),
                    str(cg.get("category") or "llm").strip().lower(),
                    str(cg.get("url") or "").strip(),
                    str(cg.get("api_key") or "").strip(),
                    str(cg.get("api_type") or "OpenAI-Compatible Gateway").strip(),
                    str(cg.get("default_model") or "").strip(),
                    str(cg.get("auth_header") or "").strip(),
                    str(cg.get("resource_id") or "").strip(),
                    400 + idx,
                    now,
                ),
            )

        c.execute(
            "INSERT OR REPLACE INTO app_meta (key, value) VALUES ('api_connections_seeded_v1', '1')"
        )

    if conn is not None:
        _seed(conn)
    else:
        with db() as c:
            _seed(c)


def list_api_connections(
    category: str | None = None,
    include_secret: bool = False,
    conn: sqlite3.Connection | None = None,
) -> list[dict[str, Any]]:
    """ดึงรายการการเชื่อมต่อทั้งหมดจากตาราง api_connections (ซ่อนคีย์จริงเป็น masked_key เว้นแต่ include_secret=True)"""
    def _read(c: sqlite3.Connection) -> list[dict[str, Any]]:
        ensure_seeded_api_connections(c)
        if category:
            rows = c.execute(
                "SELECT * FROM api_connections WHERE category = ? ORDER BY sort_order ASC, updated_at ASC",
                (category.strip().lower(),),
            ).fetchall()
        else:
            rows = c.execute(
                "SELECT * FROM api_connections ORDER BY sort_order ASC, updated_at ASC"
            ).fetchall()

        out: list[dict[str, Any]] = []
        for r in rows:
            raw_k = r["api_key"] or ""
            is_no_key = r["id"] == "emb_huggingface" or str(r["url"]).startswith("local://")
            item: dict[str, Any] = {
                "id": r["id"],
                "name": r["name"],
                "category": r["category"],
                "url": r["url"],
                "api_type": r["api_type"],
                "default_model": r["default_model"] or "",
                "auth_header": r["auth_header"] or "",
                "resource_id": r["resource_id"] or "",
                "has_key": True if is_no_key else bool(raw_k),
                "no_key_needed": is_no_key,
                "masked_key": "" if is_no_key else mask_secret_key(raw_k),
                "can_delete": True,
                "is_custom_added": True,
            }
            if include_secret:
                item["api_key"] = raw_k
            out.append(item)
        return out

    if conn is not None:
        return _read(conn)
    with db() as c:
        return _read(c)


def get_api_connection(
    conn_id: str,
    include_secret: bool = True,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any] | None:
    """ค้นหาการเชื่อมต่อ 1 รายการตามรหัส id (รองรับเทียบทั้งชื่อตรงและ emb_<id>)"""
    clean_id = (conn_id or "").strip().lower()
    if not clean_id:
        return None

    def _find(c: sqlite3.Connection) -> dict[str, Any] | None:
        ensure_seeded_api_connections(c)
        row = c.execute(
            "SELECT * FROM api_connections WHERE LOWER(id) = ? LIMIT 1",
            (clean_id,),
        ).fetchone()
        if not row:
            return None
        raw_k = row["api_key"] or ""
        is_no_key = row["id"] == "emb_huggingface" or str(row["url"]).startswith("local://")
        item: dict[str, Any] = {
            "id": row["id"],
            "name": row["name"],
            "category": row["category"],
            "url": row["url"],
            "api_type": row["api_type"],
            "default_model": row["default_model"] or "",
            "auth_header": row["auth_header"] or "",
            "resource_id": row["resource_id"] or "",
            "has_key": True if is_no_key else bool(raw_k),
            "no_key_needed": is_no_key,
            "masked_key": "" if is_no_key else mask_secret_key(raw_k),
            "can_delete": True,
            "is_custom_added": True,
        }
        if include_secret:
            item["api_key"] = raw_k
        return item

    if conn is not None:
        return _find(conn)
    with db() as c:
        return _find(c)


def upsert_api_connection(
    conn_id: str,
    *,
    name: str | None = None,
    category: str | None = None,
    url: str | None = None,
    api_key: str | None = None,
    api_type: str | None = None,
    default_model: str | None = None,
    auth_header: str | None = None,
    resource_id: str | None = None,
    sort_order: int | None = None,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """เพิ่มใหม่หรือแก้ไขการเชื่อมต่อในตาราง api_connections (ถ้า api_key มี '•' หรือเป็น None จะคงคีย์เดิมไว้)"""
    clean_id = (conn_id or "").strip().lower()
    if not clean_id:
        raise ValueError("รหัสการเชื่อมต่อ (id) ห้ามว่าง")

    def _write(c: sqlite3.Connection) -> dict[str, Any]:
        ensure_seeded_api_connections(c)
        existing = c.execute(
            "SELECT * FROM api_connections WHERE LOWER(id) = ? LIMIT 1",
            (clean_id,),
        ).fetchone()
        now = time.time()

        if existing:
            real_id = existing["id"]
            new_name = name.strip() if (name is not None and name.strip()) else existing["name"]
            new_cat = category.strip().lower() if (category is not None and category.strip()) else existing["category"]
            new_url = url.strip() if (url is not None and url.strip()) else existing["url"]
            new_type = api_type.strip() if (api_type is not None and api_type.strip()) else existing["api_type"]
            new_model = default_model.strip() if default_model is not None else (existing["default_model"] or "")
            new_hdr = auth_header.strip() if auth_header is not None else (existing["auth_header"] or "")
            new_res = resource_id.strip() if resource_id is not None else (existing["resource_id"] or "")
            new_key = existing["api_key"] or ""
            if api_key is not None and "•" not in api_key:
                if api_key.strip() != "":
                    new_key = api_key.strip()

            c.execute(
                """UPDATE api_connections
                   SET name = ?, category = ?, url = ?, api_key = ?, api_type = ?,
                       default_model = ?, auth_header = ?, resource_id = ?, updated_at = ?
                   WHERE id = ?""",
                (new_name, new_cat, new_url, new_key, new_type, new_model, new_hdr, new_res, now, real_id),
            )
            return get_api_connection(real_id, include_secret=False, conn=c) or {}

        cat_val = (category or "llm").strip().lower()
        default_type = api_type.strip() if (api_type and api_type.strip()) else {
            "llm": "OpenAI-Compatible LLM Gateway",
            "embedding": "OpenAI-Compatible Embedding Gateway",
            "web_search": "Web Search / Crawling API",
            "data_api": f"Data API (GET Header: {auth_header or 'api-key'})",
        }.get(cat_val, "OpenAI-Compatible Gateway")
        clean_key = "" if (api_key is None or "•" in api_key) else api_key.strip()

        c.execute(
            """INSERT INTO api_connections
               (id, name, category, url, api_key, api_type, default_model, auth_header, resource_id, sort_order, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                clean_id,
                (name or clean_id).strip(),
                cat_val,
                (url or "").strip(),
                clean_key,
                default_type,
                (default_model or "").strip(),
                (auth_header or "").strip(),
                (resource_id or "").strip(),
                int(sort_order if sort_order is not None else 500),
                now,
            ),
        )
        return get_api_connection(clean_id, include_secret=False, conn=c) or {}

    if conn is not None:
        return _write(conn)
    with db() as c:
        return _write(c)


def delete_api_connection(conn_id: str, conn: sqlite3.Connection | None = None) -> bool:
    """ลบการเชื่อมต่อออกจากตาราง api_connections ถาวร (และลบออกจาก ext_custom_connections เดิมถ้ามี)"""
    clean_id = (conn_id or "").strip().lower()
    if not clean_id:
        return False

    def _del(c: sqlite3.Connection) -> bool:
        ensure_seeded_api_connections(c)
        cur = c.execute("DELETE FROM api_connections WHERE LOWER(id) = ?", (clean_id,))
        ext = get_extended_settings(c)
        old_custom = ext.get("custom_connections") or []
        filtered = [item for item in old_custom if str(item.get("id", "")).lower() != clean_id]
        if len(filtered) != len(old_custom):
            save_extended_settings({"custom_connections": filtered}, conn=c)
        return cur.rowcount > 0

    if conn is not None:
        return _del(conn)
    with db() as c:
        return _del(c)
    
# ---------- Phase 3 Round 2: Incremental Crawl Registry ----------
def get_crawl_cache_for_origin(origin: str, conn: sqlite3.Connection | None = None) -> dict[str, tuple[str, str]]:
    """คืนแผนที่ {url: (etag, last_modified)} เฉพาะรายการที่เอกสารในคลังยังสถานะ ready อยู่"""
    prefix = origin.rstrip("/") + "/"
    sql = (
        "SELECT r.url, r.etag, r.last_modified "
        "FROM crawl_registry r "
        "JOIN documents d ON d.id = r.doc_id "
        "WHERE r.url LIKE ? AND d.status = 'ready' "
        "AND (r.etag != '' OR r.last_modified != '')"
    )
    if conn is not None:
        _ensure_migrations(conn)
        rows = conn.execute(sql, (prefix + "%",)).fetchall()
        return {r["url"]: (r["etag"] or "", r["last_modified"] or "") for r in rows}
    with db() as c:
        _ensure_migrations(c)
        rows = c.execute(sql, (prefix + "%",)).fetchall()
        return {r["url"]: (r["etag"] or "", r["last_modified"] or "") for r in rows}


def get_crawl_registry_entry(url: str, conn: sqlite3.Connection | None = None) -> dict[str, Any] | None:
    if conn is not None:
        _ensure_migrations(conn)
        row = conn.execute("SELECT * FROM crawl_registry WHERE url = ? LIMIT 1", (url,)).fetchone()
        return dict(row) if row else None
    with db() as c:
        _ensure_migrations(c)
        row = c.execute("SELECT * FROM crawl_registry WHERE url = ? LIMIT 1", (url,)).fetchone()
        return dict(row) if row else None


def upsert_crawl_registry(
    url: str,
    *,
    doc_id: str,
    content_sha256: str,
    etag: str = "",
    last_modified: str = "",
    kind: str = "page",
    source_page: str = "",
    conn: sqlite3.Connection | None = None,
) -> None:
    now = time.time()
    sql = """INSERT INTO crawl_registry
        (url, etag, last_modified, content_sha256, doc_id, kind, source_page, last_crawled_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(url) DO UPDATE SET
          etag = CASE WHEN excluded.etag != '' THEN excluded.etag ELSE crawl_registry.etag END,
          last_modified = CASE WHEN excluded.last_modified != '' THEN excluded.last_modified ELSE crawl_registry.last_modified END,
          content_sha256 = excluded.content_sha256,
          doc_id = excluded.doc_id,
          kind = excluded.kind,
          source_page = excluded.source_page,
          last_crawled_at = excluded.last_crawled_at"""
    params = (url, etag or "", last_modified or "", content_sha256, doc_id, kind, source_page or "", now)
    if conn is not None:
        _ensure_migrations(conn)
        conn.execute(sql, params)
        return
    with db() as c:
        _ensure_migrations(c)
        c.execute(sql, params)
