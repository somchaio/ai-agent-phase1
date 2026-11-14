"""api.py - FastAPI ห่อ Agent จากเฟส 3 (สร้าง Agent ครั้งเดียวตอนเริ่มเซิร์ฟเวอร์)"""
import asyncio
import contextlib
import json
import logging
import re
import secrets
import threading
import time
import web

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
# App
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


@asynccontextmanager
async def lifespan(app: FastAPI):
    clients = load_clients()
    if not clients:
        raise RuntimeError("ไม่พบ API_KEYS (หรือ API_KEY) ใน .env จึงไม่เปิดเซิร์ฟเวอร์ "
                           "(กันเปิด API โดยไม่มีรหัสป้องกัน)")
    app.state.clients = clients
    app.state.limiter = RateLimiter(int(get_env("RATE_LIMIT_PER_MIN", "30")))
    app.state.auth_limiter = RateLimiter(10)  # สมัคร/ล็อกอิน ไม่เกิน 10 ครั้งต่อนาทีต่อ IP
    init_db()
    kb = KnowledgeBase()
    app.state.kb = kb
    kb.start()
    app.state.agent = build_agent(None, None, get_env("KNOWLEDGE_FILE", "knowledge.txt"), retriever=kb, tables=kb.tables)
    log.info("starting", extra={"fields": {"clients": sorted(clients)}})

    days = float(get_env("SESSION_RETENTION_DAYS", "30"))
    purge_task = asyncio.create_task(_purge_loop(app.state.agent, days)) if days > 0 else None
    log.info("ready")
    try:
        yield
    finally:
        if purge_task:
            purge_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await purge_task
        app.state.agent.close()
        kb.close()


app = FastAPI(title="AI Agent API", version="1.1", lifespan=lifespan)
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