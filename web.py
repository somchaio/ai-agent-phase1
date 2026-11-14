"""web.py - ระบบสมาชิก + แชทหลายห้อง สำหรับหน้าเว็บ (ใช้ Agent ตัวเดียวกับ /chat)"""
import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
import time
import uuid
import re

from fastapi import File, UploadFile
from extract import ALLOWED, OLD_OFFICE, ExtractError
from knowledge import UploadTooLarge, clean_filename
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from db import db
from providers import get_env

log = logging.getLogger("agent-api")
STATIC_DIR = Path(__file__).parent / "static"
COOKIE = "session"
SESSION_SECONDS = 14 * 86400
USERNAME_PATTERN = r"^[A-Za-z0-9_.-]{3,32}$"
CHAT_ID_PATTERN = r"^[0-9a-f]{32}$"
DEFAULT_TITLE = "แชทใหม่"
PAGE_HEADERS = {
    # อนุญาตเฉพาะสคริปต์/สไตล์จากเซิร์ฟเวอร์เราเอง ลดความเสียหายถ้ามี XSS หลุด
    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
}

router = APIRouter(prefix="/web")
pages = APIRouter()

# ---------------------------------------------------------------
# รหัสผ่าน (scrypt ในไลบรารีมาตรฐาน ไม่ต้องติดตั้งเพิ่ม)
# ---------------------------------------------------------------
def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)

def hash_password(password: str) -> str:
    salt = os.urandom(16)
    return f"scrypt${salt.hex()}${_scrypt(password, salt).hex()}"

def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_hex, hash_hex = stored.split("$")
        calc = _scrypt(password, bytes.fromhex(salt_hex))
    except ValueError:
        return False
    return hmac.compare_digest(calc.hex(), hash_hex)

_DUMMY_HASH = hash_password("dummy-password")  # ใช้เมื่อไม่พบชื่อผู้ใช้ เพื่อให้เวลาตอบใกล้เคียงกัน

# ---------------------------------------------------------------
# การล็อกอิน (cookie เก็บโทเคนสุ่ม ในฐานข้อมูลเก็บเฉพาะค่า hash ของโทเคน)
# ---------------------------------------------------------------
def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

def _start_session(response: Response, user_id: int) -> None:
    token = secrets.token_urlsafe(32)
    now = time.time()
    with db() as c:
        c.execute("DELETE FROM login_sessions WHERE expires_at < ?", (now,))
        c.execute("INSERT INTO login_sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                  (_token_hash(token), user_id, now + SESSION_SECONDS))
    response.set_cookie(
        COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite="lax",
        secure=(get_env("COOKIE_SECURE", "false") or "false").lower() == "true")

def current_user(request: Request) -> dict:
    token = request.cookies.get(COOKIE)
    if token:
        now = time.time()
        with db() as c:
            row = c.execute(
                "SELECT u.id, u.username, u.is_admin FROM login_sessions s "
                "JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?",
                (_token_hash(token), now)).fetchone()
            if row:
                try:
                    c.execute("UPDATE users SET last_active = ? WHERE id = ?", (now, row["id"]))
                except sqlite3.Error:
                    pass
                return dict(row)
    raise HTTPException(status_code=401, detail="กรุณาเข้าสู่ระบบ")



def _public(row) -> dict:
    return {"id": row["id"], "username": row["username"], "is_admin": bool(row["is_admin"])}

# def _throttle(request: Request) -> None:
#     ip = request.client.host if request.client else "unknown"
#     wait = request.app.state.auth_limiter.check(ip)
#     if wait:
#         raise HTTPException(status_code=429, detail="ลองบ่อยเกินไป กรุณารอสักครู่",
#                             headers={"Retry-After": str(wait)})

def _client_ip(request: Request) -> str:
    """
    คืน IP ของผู้ใช้จริง:
    - ถ้าตั้ง TRUST_PROXY=true (เช่น รันหลัง Nginx / Cloudflare / Docker Proxy) จะอ่านจาก X-Forwarded-For หรือ X-Real-IP
    - ถ้าไม่ได้ตั้ง จะใช้ request.client.host โดยตรงเพื่อป้องกันการปลอมแปลง Header
    """
    if (get_env("TRUST_PROXY", "false") or "false").strip().lower() in ("1", "true", "yes", "on"):
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            first_ip = xff.split(",")[0].strip()
            if first_ip:
                return first_ip
        xri = request.headers.get("x-real-ip", "").strip()
        if xri:
            return xri
    return request.client.host if request.client else "unknown"


def _throttle(request: Request) -> None:
    ip = _client_ip(request)
    wait = request.app.state.auth_limiter.check(ip)
    if wait:
        raise HTTPException(status_code=429, detail="ลองบ่อยเกินไป กรุณารอสักครู่",
                            headers={"Retry-After": str(wait)})


class RegisterRequest(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    password: str = Field(min_length=8, max_length=128)

class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)

@router.post("/register")
def register(body: RegisterRequest, request: Request, response: Response) -> dict:
    _throttle(request)
    if (get_env("ALLOW_REGISTRATION", "true") or "true").lower() != "true":
        raise HTTPException(status_code=403, detail="ปิดรับสมาชิกใหม่")
    pw_hash = hash_password(body.password)
    try:
        with db() as c:
            # ผู้ใช้คนแรกของระบบเป็น admin (คำนวณในคำสั่งเดียวกัน กันสมัครพร้อมกันแล้วได้ admin สองคน)
            cur = c.execute(
                "INSERT INTO users (username, password_hash, is_admin, created_at) "
                "SELECT ?, ?, (SELECT COUNT(*) = 0 FROM users), ?",
                (body.username, pw_hash, time.time()))
            row = c.execute("SELECT id, username, is_admin FROM users WHERE id = ?",
                            (cur.lastrowid,)).fetchone()
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="ชื่อผู้ใช้นี้ถูกใช้แล้ว")
    _start_session(response, row["id"])
    return _public(row)

@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response) -> dict:
    _throttle(request)
    with db() as c:
        row = c.execute("SELECT id, username, is_admin, password_hash FROM users WHERE username = ?",
                        (body.username,)).fetchone()
    ok = verify_password(body.password, row["password_hash"] if row else _DUMMY_HASH)
    if not row or not ok:
        # log.warning("login_failed", extra={"fields": {"ip": request.client.host if request.client else ""}})
        log.warning("login_failed", extra={"fields": {"ip": _client_ip(request)}})
        raise HTTPException(status_code=401, detail="ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง")
    _start_session(response, row["id"])
    return _public(row)

@router.post("/logout")
def logout(request: Request, response: Response) -> dict:
    token = request.cookies.get(COOKIE)
    if token:
        with db() as c:
            c.execute("DELETE FROM login_sessions WHERE token_hash = ?", (_token_hash(token),))
    response.delete_cookie(COOKIE)
    return {"ok": True}

@router.get("/me")
def me(user: dict = Depends(current_user)) -> dict:
    return {"id": user["id"], "username": user["username"], "is_admin": bool(user["is_admin"])}

# ---------------------------------------------------------------
# แชท (ทุกคำสั่งตรวจว่าแชทเป็นของผู้ใช้คนนั้น ไม่เช่นนั้นตอบ 404)
# ---------------------------------------------------------------
def _thread(chat_id: str) -> str:
    return f"webchat/{chat_id}"  # "/" ไม่อยู่ในชื่อ client ของ API จึงไม่ชนกับ session ของ /chat

def _own_chat(conn, chat_id: str, user_id: int):
    row = conn.execute("SELECT id, title FROM chats WHERE id = ? AND user_id = ?",
                       (chat_id, user_id)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="ไม่พบแชทนี้")
    return row

class SendRequest(BaseModel):
    chat_id: str | None = Field(default=None, pattern=CHAT_ID_PATTERN)
    message: str = Field(min_length=1, max_length=2000)

class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=80)

@router.get("/chats")
def list_chats(user: dict = Depends(current_user)) -> list[dict]:
    with db() as c:
        rows = c.execute("SELECT id, title, updated_at FROM chats WHERE user_id = ? "
                         "ORDER BY updated_at DESC", (user["id"],)).fetchall()
    return [dict(r) for r in rows]

@router.get("/chats/{chat_id}/messages")
def chat_messages(chat_id: str, user: dict = Depends(current_user)) -> list[dict]:
    if not (len(chat_id) == 32 and all(ch in "0123456789abcdef" for ch in chat_id)):
        raise HTTPException(status_code=404, detail="ไม่พบแชทนี้")
    with db() as c:
        _own_chat(c, chat_id, user["id"])
        rows = c.execute("SELECT role, content, agent, tools, ask_web, created_at "
                 "FROM messages WHERE chat_id = ? ORDER BY id", (chat_id,)).fetchall()
    return [{"role": r["role"], "content": r["content"], "agent": r["agent"] or "",
             "tools": json.loads(r["tools"] or "[]"),
             "ask_web": bool(r["ask_web"])} for r in rows]     # ← เพิ่ม
            
@router.post("/chat")
def send(body: SendRequest, request: Request, user: dict = Depends(current_user)) -> dict:
    wait = request.app.state.limiter.check(f"user:{user['id']}")
    if wait:
        raise HTTPException(status_code=429, detail="ส่งข้อความถี่เกินกำหนด กรุณารอสักครู่",
                            headers={"Retry-After": str(wait)})
    agent = request.app.state.agent

    is_new = body.chat_id is None
    title = DEFAULT_TITLE
    if is_new:
        chat_id = uuid.uuid4().hex
    else:
        chat_id = body.chat_id
        with db() as c:
            title = _own_chat(c, chat_id, user["id"])["title"]

    started = time.perf_counter()
    try:
        res = agent.chat(body.message, _thread(chat_id))
    except Exception as e:
        log.exception("web_chat_error", extra={"fields": {"user": user["id"]}})
        if is_new:
            agent.reset(_thread(chat_id))  # ไม่ทิ้งประวัติครึ่งทางของแชทที่ยังไม่ถูกสร้าง
        if type(e).__name__ == "RateLimitError":
            raise HTTPException(status_code=429, detail="โควตาของโมเดลเต็มชั่วคราว กรุณารอสักครู่แล้วลองใหม่",
                                headers={"Retry-After": "30"})
        raise HTTPException(status_code=502, detail="Agent ประมวลผลไม่สำเร็จ ลองใหม่อีกครั้ง")

    now = time.time()
    try:
        with db() as c:
            if is_new:
                title = " ".join(body.message.split())[:40] or DEFAULT_TITLE
                c.execute("INSERT INTO chats (id, user_id, title, created_at, updated_at) "
                          "VALUES (?, ?, ?, ?, ?)", (chat_id, user["id"], title, now, now))
            else:
                c.execute("UPDATE chats SET updated_at = ? WHERE id = ?", (now, chat_id))
            c.execute("INSERT INTO messages (chat_id, role, content, created_at) VALUES (?, 'user', ?, ?)",
                      (chat_id, body.message, now))
            c.execute("UPDATE messages SET ask_web = 0 WHERE chat_id = ? AND ask_web = 1", (chat_id,))
            c.execute("INSERT INTO messages (chat_id, role, content, agent, tools, ask_web, created_at) "
                      "VALUES (?, 'assistant', ?, ?, ?, ?, ?)",
                      (chat_id, res.answer, res.agent, json.dumps(res.tools_used),
                       int(res.ask_web), now))
    except sqlite3.IntegrityError:  # แชทถูกลบระหว่างที่ Agent กำลังตอบ
        agent.reset(_thread(chat_id))
        raise HTTPException(status_code=404, detail="ไม่พบแชทนี้")

    log.info("web_chat", extra={"fields": {
        "user": user["id"], "agent": res.agent, "tools": res.tools_used,
        "ms": int((time.perf_counter() - started) * 1000)}})  # ไม่บันทึกเนื้อหาข้อความ
    return {"chat_id": chat_id, "title": title, "answer": res.answer,
            "agent": res.agent, "tools": res.tools_used, "ask_web": res.ask_web}

@router.patch("/chats/{chat_id}")
def rename_chat(chat_id: str, body: RenameRequest, user: dict = Depends(current_user)) -> dict:
    title = " ".join(body.title.split())
    if not title:
        raise HTTPException(status_code=422, detail="ชื่อแชทว่างไม่ได้")
    with db() as c:
        cur = c.execute("UPDATE chats SET title = ? WHERE id = ? AND user_id = ?",
                        (title, chat_id, user["id"]))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="ไม่พบแชทนี้")
    return {"id": chat_id, "title": title}

@router.delete("/chats/{chat_id}")
def delete_chat(chat_id: str, request: Request, user: dict = Depends(current_user)) -> dict:
    with db() as c:
        cur = c.execute("DELETE FROM chats WHERE id = ? AND user_id = ?", (chat_id, user["id"]))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="ไม่พบแชทนี้")
    request.app.state.agent.reset(_thread(chat_id))  # ลบประวัติฝั่ง Agent ด้วย
    return {"deleted": chat_id}

# ---------------------------------------------------------------
# Knowledge (ฐานความรู้ใช้ร่วมกันทั้งระบบ: ทุกคนอัปโหลดได้ ลบได้เฉพาะของตัวเอง admin ลบได้ทั้งหมด)
# ---------------------------------------------------------------
def _max_upload_bytes() -> int:
    try:
        mb = float(get_env("MAX_UPLOAD_MB", "20") or 20)
    except ValueError:
        mb = 20.0
    return int(mb * 1024 * 1024)


# Gemini 4 Argon วางทับฟังก์ชัน knowledge_list เดิม และเพิ่ม 2 Endpoint ต่อท้ายส่วน Knowledge ใน web.py
@router.get("/knowledge")
def knowledge_list(request: Request, user: dict = Depends(current_user)) -> dict:
    kb = request.app.state.kb
    docs = kb.list_documents()
    for d in docs:
        d["can_delete"] = bool(user["is_admin"]) or d["owner_id"] == user["id"]
        d.pop("owner_id")
    return {
        "documents": docs,
        "extensions": list(ALLOWED),
        "max_mb": round(_max_upload_bytes() / 1048576, 3),
        "is_admin": bool(user["is_admin"]),
        "crawl": kb.get_crawl_state(),
    }

class CrawlDomainsRequest(BaseModel):
    domains: list[str] = Field(default_factory=list, max_length=20)

class CrawlTriggerRequest(BaseModel):
    base_url: str = Field(default="https://www.phuket-vichit.go.th", max_length=200)

@router.put("/knowledge/domains")
def knowledge_set_domains(
    body: CrawlDomainsRequest,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    domains = request.app.state.kb.set_crawl_domains(body.domains)
    return {"domains": domains}

@router.post("/knowledge/crawl")
def knowledge_crawl(
    body: CrawlTriggerRequest,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบสั่งดึงข้อมูลจากเว็บได้")
    kb = request.app.state.kb
    state = kb.get_crawl_state()
    if state["status"].get("state") == "running":
        raise HTTPException(status_code=409, detail="กำลังดึงข้อมูลจากเว็บอยู่ กรุณารอให้เสร็จก่อน")

    import threading
    threading.Thread(
        target=lambda: kb.run_crawl(owner_id=user["id"], base_url=body.base_url),
        daemon=True,
        name="web-crawler",
    ).start()
    return {"started": True, "base_url": body.base_url}

@router.post("/knowledge")
def knowledge_upload(request: Request, file: UploadFile = File(...),
                     user: dict = Depends(current_user)) -> dict:
    if (get_env("KB_UPLOAD_ADMIN_ONLY", "false") or "false").lower() == "true" and not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบอัปโหลดเอกสารได้")
    wait = request.app.state.limiter.check(f"upload:{user['id']}")
    if wait:
        raise HTTPException(status_code=429, detail="อัปโหลดถี่เกินกำหนด กรุณารอสักครู่",
                            headers={"Retry-After": str(wait)})
    kb = request.app.state.kb
    filename = clean_filename(file.filename)
    ext = os.path.splitext(filename)[1].lower()
    if ext in OLD_OFFICE:
        raise HTTPException(status_code=415, detail="ไม่รองรับไฟล์ .doc/.xls รุ่นเก่า กรุณาบันทึกเป็น .docx/.xlsx ก่อน")
    if ext not in ALLOWED:
        raise HTTPException(status_code=415, detail=f"ไม่รองรับไฟล์ชนิดนี้ (รองรับ: {' '.join(ALLOWED)})")
    if kb.count() >= int(get_env("MAX_DOCS", "200") or 200):
        raise HTTPException(status_code=409, detail="จำนวนเอกสารเต็ม กรุณาลบเอกสารที่ไม่ใช้ก่อน")
    try:
        path, size, digest = kb.save_upload(file.file, ext, _max_upload_bytes())
    except UploadTooLarge:
        raise HTTPException(status_code=413, detail=f"ไฟล์ใหญ่เกิน {round(_max_upload_bytes() / 1048576, 3)} MB")
    except ExtractError as e:
        raise HTTPException(status_code=415, detail=str(e))
    dup = kb.find_duplicate(digest)
    if dup:
        os.remove(path)
        raise HTTPException(status_code=409, detail=f'มีไฟล์เนื้อหาเดียวกันอยู่แล้ว ("{dup}")')
    doc_id = kb.add_file(owner_id=user["id"], filename=filename, stored_path=path, size=size, sha256=digest)
    log.info("kb_upload", extra={"fields": {"user": user["id"], "ext": ext, "bytes": size}})
    return {"id": doc_id, "status": "processing"}

@router.delete("/knowledge/{doc_id}")
def knowledge_delete(doc_id: str, request: Request, user: dict = Depends(current_user)) -> dict:
    kb = request.app.state.kb
    doc = kb.get_document(doc_id) if re.fullmatch(CHAT_ID_PATTERN, doc_id) else None
    if not doc:
        raise HTTPException(status_code=404, detail="ไม่พบเอกสารนี้")
    if doc["owner_id"] != user["id"] and not user["is_admin"]:
        raise HTTPException(status_code=403, detail="ลบได้เฉพาะเอกสารที่คุณอัปโหลด")
    if doc["status"] == "processing":
        raise HTTPException(status_code=409, detail="เอกสารกำลังประมวลผล กรุณารอให้เสร็จก่อน")
    kb.delete_document(doc_id)
    return {"deleted": doc_id}

# ---------------------------------------------------------------
# Settings (ขั้น C: เฉพาะผู้ดูแลระบบ)
# ---------------------------------------------------------------
class SettingsUpdateRequest(BaseModel):
    llm_provider: str = "groq"
    groq_model: str = "openai/gpt-oss-20b"
    gemini_model: str = "gemini-2.5-flash"
    matcha_model: str = "gpt-4o-mini"
    openrouter_model: str = "openai/gpt-4o-mini"
    custom_base_url: str = "http://localhost:11434/v1"
    custom_model: str = "gpt-4o-mini"
    temperature: float = 0.1
    embedding_provider: str = "huggingface"
    hf_embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    gemini_embedding_model: str = "models/gemini-embedding-001"
    matcha_embedding_model: str = "Qwen3-Embedding-4B"
    openrouter_embedding_model: str = "openai/text-embedding-3-small"
    custom_embedding_model: str = "bge-m3"
    chunk_size: int = 500
    chunk_overlap: int = 50
    top_k: int = 4
    kb_max_distance: float = 0.67
    ocr_provider: str = "tesseract"
    ocr_vision_model: str = "ict-vllm/typhoon-ocr-1-5"
    search_allowed_domains: str = ""
    crawl_domains: list[str] = Field(default_factory=list)


class TableNarrativeRequest(BaseModel):
    narrative: list[str] = Field(default_factory=list)


@router.get("/settings")
def settings_get(request: Request, user: dict = Depends(current_user)) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    return request.app.state.kb.get_settings_view()


@router.put("/settings")
def settings_update(
    body: SettingsUpdateRequest,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    kb = request.app.state.kb
    try:
        view = kb.update_settings(body.model_dump())
        # สร้าง Agent ใหม่เพื่อให้ใช้โมเดล LLM และ Temperature ที่เพิ่งเลือกทันที
        from agents.graph import build_agent
        old_agent = getattr(request.app.state, "agent", None)
        request.app.state.agent = build_agent(
            None,
            None,
            get_env("KNOWLEDGE_FILE", "knowledge.txt"),
            retriever=kb,
            tables=kb.tables,
        )
        if old_agent is not None:
            try:
                old_agent.close()
            except Exception:
                pass
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        log.exception("settings_update_failed")
        raise HTTPException(status_code=500, detail=f"บันทึกการตั้งค่าไม่สำเร็จ: {e}")
    return view


@router.post("/settings/rebuild")
def settings_rebuild(request: Request, user: dict = Depends(current_user)) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    count = request.app.state.kb.rebuild_online()
    return {"rebuilding": count}


@router.put("/settings/tables/{table_name}")
def settings_table_narrative(
    table_name: str,
    body: TableNarrativeRequest,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    try:
        return request.app.state.kb.update_table_narrative(table_name, body.narrative)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

class ConnectionTestRequest(BaseModel):
    target: str = Field(pattern="^(llm|embedding|ocr)$")
    llm_provider: str | None = None
    matcha_model: str | None = None
    openrouter_model: str | None = None
    groq_model: str | None = None
    gemini_model: str | None = None
    custom_base_url: str | None = None
    custom_model: str | None = None
    embedding_provider: str | None = None
    hf_embedding_model: str | None = None
    matcha_embedding_model: str | None = None
    openrouter_embedding_model: str | None = None
    gemini_embedding_model: str | None = None
    custom_embedding_model: str | None = None
    ocr_provider: str | None = None
    ocr_vision_model: str | None = None


class ProbeDomainRequest(BaseModel):
    url: str = Field(min_length=3, max_length=300)


@router.post("/settings/test")
def settings_test_connection(
    body: ConnectionTestRequest,
    user: dict = Depends(current_user),
) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    from providers import test_embedding_connection, test_llm_connection, test_ocr_connection
    data = body.model_dump()
    try:
        if body.target == "llm":
            return test_llm_connection(data)
        if body.target == "embedding":
            return test_embedding_connection(data)
        return test_ocr_connection(data)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"เชื่อมต่อไม่สำเร็จ: {e}")


@router.post("/settings/probe")
def settings_probe_domain(
    body: ProbeDomainRequest,
    user: dict = Depends(current_user),
) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    from ingest.web_fetch import FetchError, probe_domain
    try:
        return probe_domain(body.url.strip())
    except FetchError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"ตรวจสอบโดเมนไม่สำเร็จ: {e}")

class ConnectionEditRequest(BaseModel):
    url: str | None = None
    api_key: str | None = None


@router.put("/settings/connections/{conn_id}")
def settings_update_connection(
    conn_id: str,
    body: ConnectionEditRequest,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    try:
        return request.app.state.kb.update_connection(conn_id, body.url, body.api_key)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


# ---------------------------------------------------------------
# Users Management (เฉพาะผู้ดูแลระบบ - ตามภาพตัวอย่าง Users.png)
# ---------------------------------------------------------------
class AdminCreateUserRequest(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    email: str = Field(default="", max_length=120)
    password: str = Field(min_length=8, max_length=128)
    is_admin: bool = False


class AdminUpdateUserRequest(BaseModel):
    username: str | None = Field(default=None, pattern=USERNAME_PATTERN)
    email: str | None = Field(default=None, max_length=120)
    is_admin: bool | None = None
    new_password: str | None = Field(default=None, max_length=128)
    sign_out_all: bool = False


@router.get("/users")
def admin_list_users(user: dict = Depends(current_user)) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    with db() as c:
        rows = c.execute(
            "SELECT id, username, COALESCE(email, '') AS email, is_admin, "
            "COALESCE(last_active, created_at) AS last_active, created_at "
            "FROM users ORDER BY id ASC"
        ).fetchall()
    return {
        "users": [
            {
                "id": r["id"],
                "username": r["username"],
                "email": r["email"],
                "is_admin": bool(r["is_admin"]),
                "last_active": r["last_active"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
    }


@router.post("/users")
def admin_create_user(body: AdminCreateUserRequest, user: dict = Depends(current_user)) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    now = time.time()
    pw_hash = hash_password(body.password)
    try:
        with db() as c:
            cur = c.execute(
                "INSERT INTO users (username, password_hash, is_admin, email, last_active, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (body.username, pw_hash, int(body.is_admin), body.email.strip(), 0, now),
            )
            uid = cur.lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="ชื่อผู้ใช้นี้มีอยู่ในระบบแล้ว")
    return {"id": uid, "username": body.username, "email": body.email.strip(), "is_admin": body.is_admin}


@router.patch("/users/{target_id}")
def admin_update_user(
    target_id: int,
    body: AdminUpdateUserRequest,
    user: dict = Depends(current_user),
) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    with db() as c:
        target = c.execute("SELECT id, username, is_admin FROM users WHERE id = ?", (target_id,)).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="ไม่พบผู้ใช้นี้")

        # ป้องกันไม่ให้ Admin ถอดสิทธิ์ตัวเองจนระบบไม่เหลือ Admin เลย
        if body.is_admin is False and target["is_admin"]:
            admin_count = c.execute("SELECT COUNT(*) FROM users WHERE is_admin = 1").fetchone()[0]
            if admin_count <= 1:
                raise HTTPException(status_code=409, detail="ไม่สามารถถอดสิทธิ์ผู้ดูแลระบบคนสุดท้ายได้")

        if body.username and body.username != target["username"]:
            try:
                c.execute("UPDATE users SET username = ? WHERE id = ?", (body.username, target_id))
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="ชื่อผู้ใช้นี้ถูกใช้แล้ว")

        if body.email is not None:
            c.execute("UPDATE users SET email = ? WHERE id = ?", (body.email.strip(), target_id))

        if body.is_admin is not None:
            c.execute("UPDATE users SET is_admin = ? WHERE id = ?", (int(body.is_admin), target_id))

        if body.new_password:
            if len(body.new_password) < 8:
                raise HTTPException(status_code=422, detail="รหัสผ่านใหม่ต้องมีอย่างน้อย 8 ตัวอักษร")
            c.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(body.new_password), target_id))

        if body.sign_out_all:
            c.execute("DELETE FROM login_sessions WHERE user_id = ?", (target_id,))

    return {"ok": True, "id": target_id}


@router.delete("/users/{target_id}")
def admin_delete_user(target_id: int, user: dict = Depends(current_user)) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    if target_id == user["id"]:
        raise HTTPException(status_code=409, detail="ไม่สามารถลบบัญชีที่กำลังล็อกอินอยู่ได้")
    with db() as c:
        cur = c.execute("DELETE FROM users WHERE id = ?", (target_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="ไม่พบผู้ใช้นี้")
    return {"deleted": target_id}

# ---------------------------------------------------------------
# หน้าเว็บ
# ---------------------------------------------------------------
@pages.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", headers=PAGE_HEADERS)