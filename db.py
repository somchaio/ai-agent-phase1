"""db.py - ฐานข้อมูลของหน้าเว็บ: ผู้ใช้ / การล็อกอิน / แชท / ข้อความ
(ประวัติที่ Agent ใช้คิดอยู่ใน memory.sqlite คนละส่วน ตารางนี้ไว้แสดงผลบนหน้าเว็บ)"""
import os
import sqlite3
from contextlib import contextmanager

from providers import get_env

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    created_at    REAL NOT NULL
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
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_chat ON messages(chat_id, id);
CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS documents (
    id          TEXT PRIMARY KEY,
    owner_id    INTEGER REFERENCES users(id) ON DELETE SET NULL,
    filename    TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'file',
    source_url  TEXT,
    stored_path TEXT,
    size_bytes  INTEGER NOT NULL DEFAULT 0,
    sha256      TEXT,
    status      TEXT NOT NULL,
    error       TEXT,
    note        TEXT,
    chunks      INTEGER NOT NULL DEFAULT 0,
    pages       INTEGER NOT NULL DEFAULT 0,
    ocr_pages   INTEGER NOT NULL DEFAULT 0,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_documents_sha ON documents(sha256);
"""


def db_path() -> str:
    return get_env("APP_DB", "./data/app.sqlite")


@contextmanager
def db():
    """เปิดการเชื่อมต่อใหม่ต่อการใช้งาน: สำเร็จ = commit, error = rollback แล้วปิดเสมอ"""
    conn = sqlite3.connect(db_path(), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")  # จำเป็นให้ ON DELETE CASCADE ทำงาน
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def _ensure_migrations(c) -> None:
    msg_cols = {r[1] for r in c.execute("PRAGMA table_info(messages)")}
    if msg_cols and "ask_web" not in msg_cols:
        c.execute("ALTER TABLE messages ADD COLUMN ask_web INTEGER NOT NULL DEFAULT 0")

    doc_cols = {r[1] for r in c.execute("PRAGMA table_info(documents)")}
    if doc_cols and "note" not in doc_cols:
        c.execute("ALTER TABLE documents ADD COLUMN note TEXT")

    user_cols = {r[1] for r in c.execute("PRAGMA table_info(users)")}
    if user_cols:
        if "email" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN email TEXT DEFAULT ''")
        if "last_active" not in user_cols:
            c.execute("ALTER TABLE users ADD COLUMN last_active REAL DEFAULT 0")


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
