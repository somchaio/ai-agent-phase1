"""api.py - FastAPI ห่อ Agent จากเฟส 3 (สร้าง Agent ครั้งเดียวตอนเริ่มเซิร์ฟเวอร์)"""
import asyncio
import contextlib
import json
import logging
import re
import secrets
import sqlite3
import threading
import time
import db
import web
import sheets_sync
import external_db
import smart_api_chat

from fastapi.staticfiles import StaticFiles
from db import init_db
from ratelimit import RateLimiter
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field
from agents.graph import build_agent
from providers import get_env
from knowledge import KnowledgeBase

SESSION_PATTERN = r"^[A-Za-z0-9_.:-]+$"
CLIENT_NAME = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
MIN_KEY_LENGTH = 16
PURGE_INTERVAL_SECONDS = 3600


# ---------------------------------------------------------------
# Logging แบบ JSON (บรรทัดละ 1 เหตุการณ์) ไม่บันทึกเนื้อหาข้อความของผู้ใช้
# ---------------------------------------------------------------
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
                "level": record.levelname, "event": record.getMessage()}
        data.update(getattr(record, "fields", {}))
        if record.exc_info:
            data["exception"] = self.formatException(record.exc_info)
        return json.dumps(data, ensure_ascii=False)


def _setup_logging() -> logging.Logger:
    logger = logging.getLogger("agent-api")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.setLevel((get_env("LOG_LEVEL", "INFO") or "INFO").upper())
    logger.propagate = False
    return logger


log = _setup_logging()


# ---------------------------------------------------------------
# Client / API key
# ---------------------------------------------------------------
def load_clients() -> dict[str, str]:
    """อ่าน API_KEYS=ชื่อ:key,ชื่อ:key (ถ้าไม่มีจะใช้ API_KEY เดิมเป็น client ชื่อ default)"""
    clients: dict[str, str] = {}
    for item in (get_env("API_KEYS") or "").split(","):
        item = item.strip()
        if not item:
            continue
        name, sep, key = item.partition(":")
        name, key = name.strip(), key.strip()
        if not sep or not CLIENT_NAME.match(name):
            raise RuntimeError("API_KEYS ต้องอยู่ในรูปแบบ ชื่อ:key,ชื่อ:key (ชื่อใช้ได้เฉพาะ A-Z a-z 0-9 _ -)")
        clients[name] = key
    legacy = get_env("API_KEY")
    if legacy and not clients:
        clients["default"] = legacy.strip()
    for name, key in clients.items():
        if len(key) < MIN_KEY_LENGTH:
            raise RuntimeError(f"key ของ client '{name}' สั้นเกินไป (ต้องอย่างน้อย {MIN_KEY_LENGTH} ตัวอักษร)")
    return clients


def require_client(request: Request, x_api_key: str | None = Header(default=None)) -> str:
    """ตรวจ key แล้วคืนชื่อ client (ตรวจครบทุก key เพื่อไม่ให้เวลาตอบเผยว่าตรงกับตัวไหน)"""
    if x_api_key:
        provided, matched = x_api_key.encode(), None
        for name, key in request.app.state.clients.items():
            if secrets.compare_digest(provided, key.encode()):
                matched = name
        if matched:
            return matched
    raise HTTPException(status_code=401, detail="API key ไม่ถูกต้อง")


# ---------------------------------------------------------------
# Helpers สำหรับเริ่มต้นตาราง FTS5 และตัวตั้งเวลา Auto-Crawl
# ---------------------------------------------------------------
def _init_fts_if_available() -> None:
    """สร้างตารางดัชนีคำค้น SQLite FTS5 สำหรับ Hybrid Search ตอนเริ่มเซิร์ฟเวอร์"""
    init_fn = getattr(db, "init_fts_chunks_table", None)
    if not callable(init_fn):
        log.warning("fts_init_skipped", extra={"fields": {"reason": "missing db.init_fts_chunks_table"}})
        return

    conn_factory = (
        getattr(db, "get_db_connection", None)
        or getattr(db, "connect", None)
        or getattr(db, "_connect", None)
    )
    if callable(conn_factory):
        obj = conn_factory()
        if isinstance(obj, sqlite3.Connection):
            try:
                init_fn(obj)
            finally:
                obj.close()
        else:
            with obj as conn:
                init_fn(conn)
    else:
        db_path = getattr(db, "DB_PATH", None) or get_env("DB_PATH", "./data/app.sqlite")
        with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
            init_fn(conn)

    log.info("fts_ready")


def _resolve_crawl_runner(kb: KnowledgeBase):
    """ค้นหาฟังก์ชันสั่ง Crawl เว็บไซต์จาก web.py หรือ KnowledgeBase"""
    for target, attr in (
        (web, "run_crawler_job"),
        (web, "crawl_site"),
        (kb, "crawl"),
        (kb, "crawl_site"),
    ):
        fn = getattr(target, attr, None)
        if callable(fn):
            return fn
    return None


# ---------------------------------------------------------------
# App & Lifespan
# ---------------------------------------------------------------
async def _purge_loop(agent, days: float) -> None:
    while True:
        await asyncio.sleep(PURGE_INTERVAL_SECONDS)
        try:
            purged = await asyncio.to_thread(agent.purge_expired, days)
            if purged:
                log.info("purge_sessions", extra={"fields": {"purged": purged}})
        except Exception:
            log.exception("purge_failed")

class _UnconfiguredAgent:
    def __init__(self, reason: str):
        self.reason = reason

    def chat(self, *args, **kwargs):
        raise RuntimeError(self.reason)

    async def stream_chat(self, *args, **kwargs):
        yield {
            "type": "token",
            "delta": (
                f"⚠️ **ยังไม่ได้ตั้งค่า API Key ของโมเดลภาษาหลัก**\n\n"
                f"สาเหตุ: `{self.reason}`\n\n"
                f"กรุณาไปที่เมนู **⚙️ Settings → 🔌 Connections** เพื่อใส่ API Key แล้วกดบันทึกครับ"
            ),
        }
        yield {"type": "meta", "agent": "system", "route": "direct", "tools": [], "ask_web": False, "sources": []}

    def reset(self, *args, **kwargs) -> None:
        pass

    def purge_expired(self, *args, **kwargs) -> int:
        return 0

    def close(self) -> None:
        pass

@asynccontextmanager
async def lifespan(app: FastAPI):
    clients = load_clients()
    if not clients:
        import secrets
        clients = {"default": secrets.token_urlsafe(24)}
        log.warning("api_keys_not_set_generated_ephemeral_key")

    app.state.clients = clients
    app.state.limiter = RateLimiter(int(get_env("RATE_LIMIT_PER_MIN", "30")))
    app.state.auth_limiter = RateLimiter(10)  # สมัคร/ล็อกอิน ไม่เกิน 10 ครั้งต่อนาทีต่อ IP

    # 1. เตรียมฐานข้อมูลหลัก และสร้างตารางดัชนีคำค้น FTS5 สำหรับ Hybrid Search + ตาราง Google Sheets
    init_db()
    _init_fts_if_available()
    sheets_sync.ensure_sheets_table()
    sheets_sync.ensure_sheets_sync_daemon(app)
    external_db.ensure_ext_db_table()
    smart_api_chat.ensure_round4_schema()

    # 2. เริ่มต้นคลังความรู้ (KnowledgeBase) และสร้าง Agent
    kb = KnowledgeBase()
    app.state.kb = kb
    kb.start()
    try:
        app.state.agent = build_agent(
            None,
            None,
            get_env("KNOWLEDGE_FILE", "knowledge.txt"),
            retriever=kb,
            tables=kb.tables,
        )
    except Exception as exc:
        log.warning("agent_startup_unconfigured", extra={"fields": {"reason": str(exc)}})
        app.state.agent = _UnconfiguredAgent(str(exc))

    log.info("starting", extra={"fields": {"clients": sorted(clients)}})

    # 3. เริ่ม Background Tasks: ล้าง Session เก่า + ตัวตั้งเวลา Auto-Crawl
    days = float(get_env("SESSION_RETENTION_DAYS", "30"))
    purge_task = asyncio.create_task(_purge_loop(app.state.agent, days)) if days > 0 else None

    crawl_task = None
    scheduler_fn = getattr(web, "auto_crawl_scheduler_loop", None)
    crawl_runner = _resolve_crawl_runner(kb)
    if callable(scheduler_fn) and crawl_runner is not None:
        crawl_task = asyncio.create_task(scheduler_fn(crawl_runner))
        log.info("auto_crawl_ready")
    else:
        log.warning(
            "auto_crawl_skipped",
            extra={"fields": {
                "has_scheduler": callable(scheduler_fn),
                "has_runner": crawl_runner is not None,
            }},
        )

    log.info("ready")
    try:
        yield
    finally:
        if crawl_task:
            crawl_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await crawl_task
        if purge_task:
            purge_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await purge_task
        app.state.agent.close()
        kb.close()

app = FastAPI(title="AI Agent API", version="1.1", lifespan=lifespan)
app.include_router(sheets_sync.sheets_router)
app.include_router(external_db.ext_db_router)
app.include_router(smart_api_chat.smart_router)
app.include_router(web.router)
app.include_router(web.pages)
app.mount("/static", StaticFiles(directory=web.STATIC_DIR), name="static")

class ChatRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=64, pattern=SESSION_PATTERN)
    message: str = Field(min_length=1, max_length=2000)

class ChatResponse(BaseModel):
    session_id: str
    answer: str
    agent: str
    tools_used: list[str]
    ask_web: bool = False  # เพิ่มฟิลด์นี้เพื่อให้ UI แสดงปุ่ม "ค้นเว็บ" ได้


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# ใช้ def (ไม่ใช่ async def) เพราะ Agent เป็นโค้ดแบบ blocking
# FastAPI จะรันใน thread pool ให้เอง request หนึ่งจึงไม่บล็อกคนอื่น
@app.post("/chat", response_model=ChatResponse)
def chat(body: ChatRequest, request: Request, client: str = Depends(require_client)) -> ChatResponse:
    wait = request.app.state.limiter.check(client)
    if wait:
        log.warning("rate_limited", extra={"fields": {"client": client}})
        raise HTTPException(status_code=429, detail="เรียกถี่เกินกำหนด กรุณารอสักครู่",
                            headers={"Retry-After": str(wait)})

    thread_id = f"{client}:{body.session_id}"  # แต่ละ client มีพื้นที่ session ของตัวเอง
    started = time.perf_counter()
    try:
        res = request.app.state.agent.chat(body.message, thread_id)
    except Exception:
        log.exception("agent_error", extra={"fields": {"client": client, "session": body.session_id}})
        raise HTTPException(status_code=502, detail="Agent ประมวลผลไม่สำเร็จ ลองใหม่อีกครั้ง")

    log.info("chat", extra={"fields": {
        "client": client, "session": body.session_id, "agent": res.agent,
        "tools": res.tools_used, "ms": int((time.perf_counter() - started) * 1000)}})
    return ChatResponse(session_id=body.session_id, answer=res.answer, agent=res.agent,
                        tools_used=res.tools_used, ask_web=res.ask_web)


@app.delete("/sessions/{session_id}")
def delete_session(session_id: str, request: Request, client: str = Depends(require_client)) -> dict:
    if not re.match(SESSION_PATTERN, session_id) or len(session_id) > 64:
        raise HTTPException(status_code=422, detail="session_id ไม่ถูกต้อง")
    request.app.state.agent.reset(f"{client}:{session_id}")
    return {"deleted": session_id}


