"""web.py - ระบบสมาชิก (ชื่อ-นามสกุล + ตรวจอีเมลซ้ำ + อนุมัติผ่านอีเมล) + แชท Streaming SSE + Hybrid/RBAC/Auto-Crawl"""
import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import AsyncGenerator

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from db import (
    db,
    delete_api_connection,
    delete_doc_from_fts,
    email_exists,
    ensure_phase2_columns,
    get_admin_notification_emails,
    get_api_connection,
    get_extended_settings,
    index_chunks_to_fts,
    normalize_user_role,
    save_extended_settings,
    send_system_email,
    upsert_api_connection,
)
from extract import ALLOWED, OLD_OFFICE, ExtractError
from knowledge import UploadTooLarge, clean_filename
from providers import get_env

log = logging.getLogger("agent-api")
STATIC_DIR = Path(__file__).parent / "static"
COOKIE = "session"
SESSION_SECONDS = 14 * 86400
USERNAME_PATTERN = r"^[A-Za-z0-9_.-]{3,32}$"
CHAT_ID_PATTERN = r"^[0-9a-f]{32}$"
EMAIL_SIMPLE_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DEFAULT_TITLE = "แชทใหม่"
PAGE_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
}

router = APIRouter(prefix="/web")
pages = APIRouter()

_auto_crawl_started = False
_auto_crawl_lock = threading.Lock()


# ---------------------------------------------------------------
# ตัวตั้งเวลา Auto-Crawl อัตโนมัติ (Background Daemon)
# ---------------------------------------------------------------
def ensure_auto_crawl_daemon(app) -> None:
    global _auto_crawl_started
    if _auto_crawl_started:
        return
    with _auto_crawl_lock:
        if _auto_crawl_started:
            return
        _auto_crawl_started = True

        def _loop() -> None:
            while True:
                time.sleep(60)
                try:
                    kb = getattr(app.state, "kb", None)
                    if kb is None:
                        continue
                    ext = get_extended_settings()
                    if not ext.get("auto_crawl_enabled"):
                        continue
                    now_ts = int(time.time())
                    interval_sec = max(1, int(ext.get("auto_crawl_interval_hours") or 24)) * 3600
                    next_run = int(ext.get("auto_crawl_next_run") or 0)
                    if now_ts < next_run:
                        continue

                    crawl_state = kb.get_crawl_state() or {}
                    if (crawl_state.get("status") or {}).get("state") == "running":
                        continue

                    view = kb.get_settings_view() or {}
                    domains = view.get("crawl_domains") or ["https://www.phuket-vichit.go.th"]
                    admin_id = 1
                    try:
                        with db() as c:
                            r = c.execute("SELECT id FROM users WHERE is_admin = 1 ORDER BY id ASC LIMIT 1").fetchone()
                            if r:
                                admin_id = r["id"]
                    except Exception:
                        pass

                    for dom in domains:
                        dom_clean = dom.strip()
                        if not dom_clean:
                            continue
                        base_url = dom_clean if dom_clean.startswith("http") else f"https://{dom_clean}"
                        kb.run_crawl(owner_id=admin_id, base_url=base_url)

                    done_ts = int(time.time())
                    save_extended_settings(
                        {
                            "auto_crawl_last_run": done_ts,
                            "auto_crawl_next_run": done_ts + interval_sec,
                        }
                    )
                    _sync_fts_from_kb(kb)
                except Exception as err:
                    log.warning("auto_crawl_daemon_error", extra={"fields": {"err": str(err)}})

        threading.Thread(target=_loop, daemon=True, name="auto-crawl-scheduler").start()


def _sync_fts_from_kb(kb) -> None:
    try:
        col = getattr(kb, "_col", None) or getattr(kb, "_collection", None) or getattr(kb, "collection", None)
        if col is None and hasattr(kb, "_open"):
            col = kb._open()
        if col is None or not hasattr(col, "get"):
            return
        data = col.get(include=["documents", "metadatas"])
        ids = data.get("ids") or []
        docs = data.get("documents") or []
        metas = data.get("metadatas") or []
        by_doc: dict[str, dict] = {}
        for cid, txt, meta in zip(ids, docs, metas):
            m = meta or {}
            did = str(m.get("doc_id") or m.get("document_id") or "kb")
            fname = str(m.get("filename") or m.get("source") or "เอกสาร")
            surl = m.get("source_url") or m.get("url") or ""
            by_doc.setdefault(did, {"filename": fname, "source_url": surl, "chunks": []})
            by_doc[did]["chunks"].append(
                {
                    "chunk_id": cid,
                    "page": m.get("page"),
                    "text": txt or "",
                }
            )
        for did, info in by_doc.items():
            index_chunks_to_fts(did, info["filename"], info["chunks"], source_url=info["source_url"])
    except Exception:
        pass


# ---------------------------------------------------------------
# รหัสผ่าน (scrypt)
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


_DUMMY_HASH = hash_password("dummy-password")


# ---------------------------------------------------------------
# การล็อกอิน, ตรวจอีเมลซ้ำ & อนุมัติสมาชิกผ่านอีเมล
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
    ensure_auto_crawl_daemon(request.app)
    ensure_phase2_columns()
    token = request.cookies.get(COOKIE)
    if token:
        now = time.time()
        with db() as c:
            row = c.execute(
                "SELECT u.id, u.username, COALESCE(u.first_name, '') AS first_name, "
                "COALESCE(u.last_name, '') AS last_name, u.is_admin, "
                "COALESCE(u.role, 'user') AS role, "
                "COALESCE(u.is_approved, 1) AS is_approved "
                "FROM login_sessions s "
                "JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?",
                (_token_hash(token), now)).fetchone()
            if row and (row["is_approved"] or row["is_admin"]):
                try:
                    c.execute("UPDATE users SET last_active = ? WHERE id = ?", (now, row["id"]))
                except sqlite3.Error:
                    pass
                u_dict = dict(row)
                eff_role = normalize_user_role(
                    "admin" if u_dict["is_admin"] else u_dict.get("role"),
                    u_dict["is_admin"],
                )
                u_dict["role"] = eff_role
                u_dict["is_admin"] = int(eff_role == "admin")
                u_dict["is_editor"] = eff_role == "editor"
                u_dict["can_web_search"] = eff_role in ("admin", "editor")
                return u_dict
    raise HTTPException(status_code=401, detail="กรุณาเข้าสู่ระบบ")


def _user_role(user: dict) -> str:
    return normalize_user_role(user.get("role"), user.get("is_admin"))


def is_kb_editor_or_admin(user: dict) -> bool:
    return _user_role(user) in ("admin", "editor")


def require_admin(user: dict) -> None:
    """อนุญาตเฉพาะ Admin เท่านั้น"""
    if _user_role(user) != "admin":
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบ (Admin) เท่านั้น")


def require_kb_editor_or_admin(user: dict) -> None:
    """อนุญาตเฉพาะ Admin หรือ Knowledge Editor เท่านั้น"""
    if _user_role(user) not in ("admin", "editor"):
        raise HTTPException(
            status_code=403,
            detail="เฉพาะผู้ดูแลระบบ (Admin) หรือผู้ดูแลคลังความรู้ (Knowledge Editor) เท่านั้น",
        )


def _format_full_name(first_name: str | None, last_name: str | None) -> str:
    return f"{(first_name or '').strip()} {(last_name or '').strip()}".strip()


def _public(row) -> dict:
    ext = get_extended_settings()
    row_keys = set(row.keys()) if hasattr(row, "keys") else set()
    fname = row["first_name"] if "first_name" in row_keys else ""
    lname = row["last_name"] if "last_name" in row_keys else ""
    is_adm_val = bool(row["is_admin"]) if "is_admin" in row_keys else False
    raw_role = row["role"] if "role" in row_keys else ("admin" if is_adm_val else "user")
    role_val = normalize_user_role("admin" if is_adm_val else raw_role, is_adm_val)
    return {
        "id": row["id"],
        "username": row["username"],
        "first_name": fname or "",
        "last_name": lname or "",
        "full_name": _format_full_name(fname, lname),
        "role": role_val,
        "is_admin": role_val == "admin",
        "is_editor": role_val == "editor",
        "can_web_search": role_val in ("admin", "editor"),
        "allow_registration": ext["allow_registration"],
        "kb_admin_only": ext["kb_admin_only"],
        "require_admin_approval": ext["require_admin_approval"],
    }


def _client_ip(request: Request) -> str:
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


class EmailCheckRequest(BaseModel):
    email: str = Field(default="", max_length=120)


class RegisterRequest(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    first_name: str = Field(default="", max_length=80)
    last_name: str = Field(default="", max_length=80)
    email: str = Field(default="", max_length=120)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


@router.get("/auth-config")
def auth_config(request: Request) -> dict:
    ensure_auto_crawl_daemon(request.app)
    ensure_phase2_columns()
    ext = get_extended_settings()
    with db() as c:
        user_count = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    allow_reg = True if user_count == 0 else bool(ext["allow_registration"])
    return {
        "allow_registration": allow_reg,
        "kb_admin_only": bool(ext["kb_admin_only"]),
        "require_admin_approval": False if user_count == 0 else bool(ext["require_admin_approval"]),
    }


@router.post("/auth/check-email")
def check_email_duplicate(body: EmailCheckRequest, request: Request) -> dict:
    """ตรวจสอบอีเมลซ้ำจากหน้าสมัครสมาชิกก่อนกดส่งคำขอให้ Admin"""
    _throttle(request)
    ensure_phase2_columns()
    clean_email = body.email.strip().lower()
    if not clean_email:
        return {"exists": False, "available": True}
    if not EMAIL_SIMPLE_RE.match(clean_email):
        raise HTTPException(status_code=422, detail="รูปแบบอีเมลไม่ถูกต้อง")
    dup = email_exists(clean_email)
    return {
        "exists": dup,
        "available": not dup,
        "detail": "อีเมลนี้ถูกใช้สมัครสมาชิกไปแล้ว กรุณาใช้อีเมลอื่น" if dup else "",
    }


@router.post("/register")
def register(body: RegisterRequest, request: Request, response: Response) -> dict:
    _throttle(request)
    ensure_phase2_columns()
    ext = get_extended_settings()

    clean_first = body.first_name.strip()
    clean_last = body.last_name.strip()
    clean_email = body.email.strip().lower()

    with db() as c:
        user_count = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        has_users = user_count > 0
        if has_users and not ext["allow_registration"]:
            raise HTTPException(status_code=403, detail="ปิดรับสมาชิกใหม่ กรุณาติดต่อผู้ดูแลระบบ")

        # 1) ตรวจชื่อผู้ใช้ซ้ำก่อน
        dup_user = c.execute(
            "SELECT 1 FROM users WHERE LOWER(username) = LOWER(?) LIMIT 1",
            (body.username.strip(),),
        ).fetchone()
        if dup_user:
            raise HTTPException(status_code=409, detail="ชื่อผู้ใช้นี้ถูกใช้แล้ว กรุณาใช้ชื่อผู้ใช้อื่น")

        is_first_admin = not has_users
        require_approval = bool(ext.get("require_admin_approval", True)) and not is_first_admin

        # 2) ตรวจรูปแบบอีเมล และตรวจอีเมลซ้ำก่อนบันทึกและก่อนส่งเมลแจ้ง Admin
        if require_approval and not clean_email:
            raise HTTPException(status_code=422, detail="กรุณาระบุอีเมลเพื่อรับแจ้งผลการอนุมัติจากผู้ดูแลระบบ")
        if clean_email and not EMAIL_SIMPLE_RE.match(clean_email):
            raise HTTPException(status_code=422, detail="รูปแบบอีเมลไม่ถูกต้อง")
        if clean_email and email_exists(clean_email, conn=c):
            raise HTTPException(
                status_code=409,
                detail="อีเมลนี้ถูกใช้สมัครสมาชิกไปแล้ว กรุณาใช้อีเมลอื่น หรือเข้าสู่ระบบด้วยบัญชีเดิม",
            )

        is_approved = 0 if require_approval else 1
        approval_token = secrets.token_urlsafe(24) if require_approval else None
        pw_hash = hash_password(body.password)

        try:
            init_role = "admin" if is_first_admin else "user"
            cur = c.execute(
                "INSERT INTO users (username, first_name, last_name, email, password_hash, "
                "is_admin, role, is_approved, approval_token, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    body.username.strip(),
                    clean_first,
                    clean_last,
                    clean_email,
                    pw_hash,
                    int(is_first_admin),
                    init_role,
                    is_approved,
                    approval_token,
                    time.time(),
                ),
            )
            row = c.execute(
                "SELECT id, username, COALESCE(first_name, '') AS first_name, "
                "COALESCE(last_name, '') AS last_name, email, is_admin, "
                "COALESCE(role, 'user') AS role, is_approved "
                "FROM users WHERE id = ?",
                (cur.lastrowid,),
            ).fetchone()
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="ชื่อผู้ใช้หรืออีเมลนี้ถูกใช้สมัครไปแล้ว")

    base_url = str(request.base_url).rstrip("/")
    full_name_str = _format_full_name(clean_first, clean_last) or "-"

    # 3) ส่งอีเมลแจ้งเตือน Admin เมื่อตรวจสอบผ่านทุกเงื่อนไขแล้วเท่านั้น
    if not is_first_admin:
        approve_url = f"{base_url}/web/users/approve-link?token={approval_token}" if require_approval else f"{base_url}/"

        def _notify_signup_emails():
            if require_approval and clean_email:
                send_system_email(
                    clean_email,
                    "[AI Agent] ได้รับคำขอสมัครสมาชิกของคุณแล้ว (รอผู้ดูแลระบบอนุมัติ)",
                    f"สวัสดีคุณ {full_name_str if full_name_str != '-' else body.username},\n\n"
                    f"ระบบได้รับคำขอสมัครสมาชิกของคุณ (ชื่อผู้ใช้: {body.username}) เรียบร้อยแล้ว\n"
                    f"ขณะนี้กำลังรอผู้ดูแลระบบ (Admin) ตรวจสอบและอนุมัติสิทธิ์การใช้งาน\n"
                    f"เมื่อได้รับการอนุมัติแล้ว ระบบจะส่งอีเมลแจ้งให้คุณทราบทันทีครับ",
                )

            admin_emails = get_admin_notification_emails()
            for adm_mail in admin_emails:
                if require_approval:
                    send_system_email(
                        adm_mail,
                        f"[AI Agent] แจ้งเตือนผู้สมัครใช้งานใหม่ (รออนุมัติ): {body.username}",
                        f"มีผู้สมัครสมาชิกใหม่รออนุมัติเข้าใช้งานระบบ AI Agent:\n"
                        f"- ชื่อผู้ใช้ (Username): {body.username}\n"
                        f"- ชื่อ-นามสกุล: {full_name_str}\n"
                        f"- อีเมล: {clean_email or '-'}\n"
                        f"- สถานะ: รอผู้ดูแลระบบอนุมัติ\n\n"
                        f"คลิกลิงก์ด้านล่างเพื่ออนุมัติทันที:\n{approve_url}\n\n"
                        f"หรือเข้าเมนู Settings -> Users บนหน้าเว็บเพื่อกดปุ่ม '✓ อนุมัติ'",
                    )
                else:
                    send_system_email(
                        adm_mail,
                        f"[AI Agent] แจ้งเตือนผู้สมัครสมาชิกใหม่: {body.username}",
                        f"มีผู้สมัครสมาชิกใหม่เข้าใช้งานระบบ AI Agent:\n"
                        f"- ชื่อผู้ใช้ (Username): {body.username}\n"
                        f"- ชื่อ-นามสกุล: {full_name_str}\n"
                        f"- อีเมล: {clean_email or '-'}\n"
                        f"- สถานะ: อนุมัติอัตโนมัติ\n",
                    )

        threading.Thread(target=_notify_signup_emails, daemon=True, name="signup-email").start()

    if require_approval:
        return {
            "pending_approval": True,
            "message": "ส่งคำขอสมัครสมาชิกเรียบร้อยแล้ว ระบบได้แจ้งเตือนผู้ดูแลระบบ (Admin) เพื่อพิจารณาอนุมัติแล้ว",
        }

    _start_session(response, row["id"])
    return _public(row)


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response) -> dict:
    _throttle(request)
    ensure_phase2_columns()
    with db() as c:
        row = c.execute(
            "SELECT id, username, COALESCE(first_name, '') AS first_name, "
            "COALESCE(last_name, '') AS last_name, is_admin, "
            "COALESCE(role, 'user') AS role, "
            "COALESCE(is_approved, 1) AS is_approved, password_hash "
            "FROM users WHERE username = ?",
            (body.username,),
        ).fetchone()
    ok = verify_password(body.password, row["password_hash"] if row else _DUMMY_HASH)
    if not row:
        log.warning("login_user_not_found", extra={"fields": {"ip": _client_ip(request)}})
        raise HTTPException(status_code=401, detail="ไม่พบบัญชีผู้ใช้นี้ในระบบ กรุณาตรวจสอบชื่อผู้ใช้หรือสมัครสมาชิก")
    if not ok:
        log.warning("login_wrong_password", extra={"fields": {"ip": _client_ip(request)}})
        raise HTTPException(status_code=401, detail="รหัสผ่านไม่ถูกต้อง")

    if not row["is_approved"] and not row["is_admin"]:
        raise HTTPException(
            status_code=403,
            detail="บัญชีของคุณอยู่ระหว่างรอผู้ดูแลระบบ (Admin) อนุมัติ กรุณาตรวจสอบอีเมลเมื่อได้รับการอนุมัติ",
        )
    _start_session(response, row["id"])
    return _public(row)


@router.get("/users/approve-link", response_class=HTMLResponse)
def approve_user_via_email_link(token: str, request: Request):
    """ลิงก์จากอีเมลของ Admin เพื่อคลิกอนุมัติผู้ใช้ได้ทันทีโดยใช้โทเคนสุ่ม"""
    ensure_phase2_columns()
    if not token or len(token) < 16:
        raise HTTPException(status_code=400, detail="ลิงก์อนุมัติไม่ถูกต้อง")

    with db() as c:
        target = c.execute(
            "SELECT id, username, COALESCE(first_name, '') AS first_name, "
            "COALESCE(last_name, '') AS last_name, COALESCE(email, '') AS email "
            "FROM users WHERE approval_token = ?",
            (token,),
        ).fetchone()
        if not target:
            return HTMLResponse(
                "<!doctype html><html lang='th'><meta charset='utf-8'><body style='font-family:sans-serif;padding:40px;text-align:center'>"
                "<h3>ไม่พบรายการรออนุมัติ หรือบัญชีนี้ได้รับการอนุมัติไปแล้ว</h3>"
                "<p><a href='/'>กลับเข้าสู่หน้าหลัก AI Agent</a></p></body></html>"
            )
        c.execute("UPDATE users SET is_approved = 1, approval_token = NULL WHERE id = ?", (target["id"],))

    base_url = str(request.base_url).rstrip("/")
    disp_name = _format_full_name(target["first_name"], target["last_name"]) or target["username"]
    if target["email"]:
        threading.Thread(
            target=send_system_email,
            args=(
                target["email"],
                "[AI Agent] บัญชีผู้ใช้งานของคุณได้รับการอนุมัติแล้ว",
                f"สวัสดีคุณ {disp_name},\n\n"
                f"ผู้ดูแลระบบได้อนุมัติบัญชีผู้ใช้งาน ({target['username']}) ของคุณเรียบร้อยแล้ว\n"
                f"คุณสามารถเข้าสู่ระบบได้ที่: {base_url}\n",
            ),
            daemon=True,
        ).start()

    return HTMLResponse(
        f"<!doctype html><html lang='th'><meta charset='utf-8'><body style='font-family:sans-serif;padding:40px;text-align:center'>"
        f"<h2 style='color:#15803d'>✓ อนุมัติผู้ใช้ '{target['username']}' ({disp_name}) เรียบร้อยแล้ว</h2>"
        f"<p>ระบบได้เปิดสิทธิ์เข้าใช้งานและส่งอีเมลแจ้งผู้ใช้งานแล้ว</p>"
        f"<p><a href='/'>กลับไปหน้าใช้งาน AI Agent</a></p></body></html>"
    )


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
    ext = get_extended_settings()
    fname = user.get("first_name") or ""
    lname = user.get("last_name") or ""
    role_val = _user_role(user)
    return {
        "id": user["id"],
        "username": user["username"],
        "first_name": fname,
        "last_name": lname,
        "full_name": _format_full_name(fname, lname),
        "role": role_val,
        "is_admin": role_val == "admin",
        "is_editor": role_val == "editor",
        "can_web_search": role_val in ("admin", "editor"),
        "allow_registration": ext["allow_registration"],
        "kb_admin_only": ext["kb_admin_only"],
        "require_admin_approval": ext["require_admin_approval"],
    }


# ---------------------------------------------------------------
# แชท + Streaming SSE
# ---------------------------------------------------------------
def _thread(chat_id: str) -> str:
    return f"webchat/{chat_id}"


def _own_chat(conn, chat_id: str, user_id: int):
    row = conn.execute("SELECT id, title FROM chats WHERE id = ? AND user_id = ?",
                       (chat_id, user_id)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="ไม่พบแชทนี้")
    return row


def _agent_to_route(agent_str: str, tools_list: list[str]) -> str:
    if any(t in tools_list for t in ("query_data_api", "search_ckan_datasets", "list_data_apis")):
        return "data-api"
    if any(t in tools_list for t in ("query_table", "list_tables", "query_external_database", "list_external_databases")):
        return "sql"
    if "research" in agent_str or "web_search" in tools_list:
        return "web"
    if "knowledge" in agent_str or "search_knowledge" in tools_list:
        return "kb-hybrid" if get_extended_settings().get("search_mode") == "hybrid" else "kb"
    return agent_str or "direct"

class SendRequest(BaseModel):
    chat_id: str | None = Field(default=None, pattern=CHAT_ID_PATTERN)
    message: str = Field(min_length=1, max_length=4000)
    allow_web: bool = False

class RenameRequest(BaseModel):
    title: str = Field(min_length=1, max_length=80)

@router.get("/chats")
def list_chats(user: dict = Depends(current_user)) -> list[dict]:
    from smart_api_chat import ensure_round4_schema
    ensure_round4_schema()
    with db() as c:
        rows = c.execute(
            "SELECT id, title, updated_at, COALESCE(is_pinned, 0) AS is_pinned, "
            "COALESCE(folder_name, '') AS folder_name "
            "FROM chats WHERE user_id = ? "
            "ORDER BY COALESCE(is_pinned, 0) DESC, updated_at DESC",
            (user["id"],),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["is_pinned"] = bool(d.get("is_pinned"))
        out.append(d)
    return out

@router.get("/chats/{chat_id}/messages")
def chat_messages(chat_id: str, user: dict = Depends(current_user)) -> list[dict]:
    if not (len(chat_id) == 32 and all(ch in "0123456789abcdef" for ch in chat_id)):
        raise HTTPException(status_code=404, detail="ไม่พบแชทนี้")
    with db() as c:
        _own_chat(c, chat_id, user["id"])
        rows = c.execute(
       "SELECT id, role, content, agent, tools, ask_web, "
       "COALESCE(sources, '[]') AS sources, COALESCE(stopped, 0) AS stopped, "
       "COALESCE(rating, 0) AS rating, COALESCE(feedback_note, '') AS feedback_note, created_at "
       "FROM messages WHERE chat_id = ? ORDER BY id",
       (chat_id,),
   ).fetchall()

    out = []
    for r in rows:
        tools_list = json.loads(r["tools"] or "[]")
        agent_val = r["agent"] or ""
        try:
            sources_list = json.loads(r["sources"] or "[]")
        except json.JSONDecodeError:
            sources_list = []
        out.append(
            {
                "role": r["role"],
                "content": r["content"],
                "agent": agent_val,
                "route": _agent_to_route(agent_val, tools_list) if r["role"] == "assistant" else "",
                "tools": tools_list,
                "ask_web": bool(r["ask_web"]) and is_kb_editor_or_admin(user),
                "sources": sources_list,
                "stopped": bool(r["stopped"]),
                "id": r["id"],
                "rating": int(r["rating"] or 0),
                "feedback_note": r["feedback_note"] or "",
            }
        )
    return out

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

    can_web_search = is_kb_editor_or_admin(user)
    eff_allow_web = bool(body.allow_web and can_web_search)
    started = time.perf_counter()
    try:
        try:
            res = agent.chat(
                body.message,
                _thread(chat_id),
                allow_web=eff_allow_web,
                can_web_search=can_web_search,
            )
        except TypeError:
            try:
                res = agent.chat(body.message, _thread(chat_id), allow_web=eff_allow_web)
            except TypeError:
                res = agent.chat(body.message, _thread(chat_id))
    except Exception as e:
        log.exception("web_chat_error", extra={"fields": {"user": user["id"]}})
        if is_new:
            agent.reset(_thread(chat_id))
        if type(e).__name__ == "RateLimitError":
            raise HTTPException(status_code=429, detail="โควตาของโมเดลเต็มชั่วคราว กรุณารอสักครู่แล้วลองใหม่",
                                headers={"Retry-After": "30"})
        raise HTTPException(status_code=502, detail="Agent ประมวลผลไม่สำเร็จ ลองใหม่อีกครั้ง")

    sources_list = getattr(res, "sources", []) or []
    route_val = getattr(res, "route", "") or _agent_to_route(res.agent, res.tools_used)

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
            ask_web_final = bool(res.ask_web and can_web_search)
            cur_msg = c.execute(
                "INSERT INTO messages (chat_id, role, content, agent, tools, ask_web, sources, stopped, created_at) "
                "VALUES (?, 'assistant', ?, ?, ?, ?, ?, 0, ?)",
                (
                    chat_id,
                    res.answer,
                    res.agent,
                    json.dumps(res.tools_used, ensure_ascii=False),
                    int(ask_web_final),
                    json.dumps(sources_list, ensure_ascii=False),
                    now,
                ),
            )
    except sqlite3.IntegrityError:
        agent.reset(_thread(chat_id))
        raise HTTPException(status_code=404, detail="ไม่พบแชทนี้")

    log.info("web_chat", extra={"fields": {
        "user": user["id"], "agent": res.agent, "tools": res.tools_used,
        "ms": int((time.perf_counter() - started) * 1000)}})
    return {
        "chat_id": chat_id,
        "message_id": cur_msg.lastrowid,
        "title": title,
        "answer": res.answer,
        "agent": res.agent,
        "route": route_val,
        "tools": res.tools_used,
        "ask_web": ask_web_final,
        "sources": sources_list,
    }


def _sse_pack(event_type: str, payload: dict) -> str:
    data = {"type": event_type, **payload}
    return f"event: {event_type}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/chat/stream")
async def send_stream(body: SendRequest, request: Request, user: dict = Depends(current_user)):
    wait = request.app.state.limiter.check(f"user:{user['id']}")
    if wait:
        raise HTTPException(status_code=429, detail="ส่งข้อความถี่เกินกำหนด กรุณารอสักครู่",
                            headers={"Retry-After": str(wait)})
    agent = request.app.state.agent

    is_new = body.chat_id is None
    title = " ".join(body.message.split())[:40] or DEFAULT_TITLE
    if is_new:
        chat_id = uuid.uuid4().hex
        now_init = time.time()
        with db() as c:
            c.execute(
                "INSERT INTO chats (id, user_id, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (chat_id, user["id"], title, now_init, now_init),
            )
            c.execute(
                "INSERT INTO messages (chat_id, role, content, created_at) VALUES (?, 'user', ?, ?)",
                (chat_id, body.message, now_init),
            )
    else:
        chat_id = body.chat_id
        now_init = time.time()
        with db() as c:
            title = _own_chat(c, chat_id, user["id"])["title"]
            c.execute("UPDATE chats SET updated_at = ? WHERE id = ?", (now_init, chat_id))
            c.execute(
                "INSERT INTO messages (chat_id, role, content, created_at) VALUES (?, 'user', ?, ?)",
                (chat_id, body.message, now_init),
            )
            c.execute("UPDATE messages SET ask_web = 0 WHERE chat_id = ? AND ask_web = 1", (chat_id,))

    cancel_ev = threading.Event()

    def _persist_assistant(content: str, agent_name: str, tools_used: list, ask_web: bool, sources: list, stopped: bool) -> int | None:
        if not content.strip():
            return None
        now_save = time.time()
        try:
            with db() as c:
                c.execute("UPDATE chats SET updated_at = ? WHERE id = ?", (now_save, chat_id))
                cur = c.execute(
            "INSERT INTO messages (chat_id, role, content, agent, tools, ask_web, sources, stopped, created_at) "
            "VALUES (?, 'assistant', ?, ?, ?, ?, ?, ?, ?)",
            (   chat_id,
                content,
                agent_name,
                json.dumps(tools_used, ensure_ascii=False),
                int(ask_web),
                json.dumps(sources, ensure_ascii=False),
                int(stopped),
                now_save,
            ),
            )
            return cur.lastrowid
        except sqlite3.Error:
            return None

    async def event_generator() -> AsyncGenerator[str, None]:
        accumulated = ""
        agent_name = ""
        route_val = "direct"
        tools_used: list[str] = []
        ask_web = False
        sources: list[dict] = []
        started = time.perf_counter()

        can_web_search = is_kb_editor_or_admin(user)
        eff_allow_web = bool(body.allow_web and can_web_search)
        try:
            yield _sse_pack("status", {"chat_id": chat_id, "message": "🧭 กำลังวิเคราะห์คำถาม..."})

            if hasattr(agent, "stream_chat"):
                try:
                    stream_iter = agent.stream_chat(
                        body.message,
                        _thread(chat_id),
                        allow_web=eff_allow_web,
                        cancel_event=cancel_ev,
                        can_web_search=can_web_search,
                    )
                except TypeError:
                    stream_iter = agent.stream_chat(
                        body.message, _thread(chat_id), allow_web=eff_allow_web, cancel_event=cancel_ev
                    )
                async for evt in stream_iter:
                    if await request.is_disconnected():
                        cancel_ev.set()
                        _persist_assistant(accumulated, agent_name, tools_used, False, sources, True)
                        return

                    etype = evt.get("type")
                    if etype == "status":
                        yield _sse_pack("status", {"chat_id": chat_id, "message": evt.get("message", "")})
                    elif etype == "token":
                        delta = evt.get("delta", "")
                        if delta:
                            accumulated += delta
                            yield _sse_pack("token", {"delta": delta})
                    elif etype == "meta":
                        agent_name = evt.get("agent", "")
                        route_val = evt.get("route", "direct")
                        tools_used = evt.get("tools", [])
                        ask_web = bool(evt.get("ask_web", False) and can_web_search)
                        sources = evt.get("sources", [])
                        if not accumulated and evt.get("answer"):
                            accumulated = evt["answer"]
                            yield _sse_pack("token", {"delta": accumulated})
                    elif etype == "error":
                        detail = (
                            "โควตาของโมเดลเต็มชั่วคราว กรุณารอสักครู่แล้วลองใหม่"
                            if evt.get("error_type") == "RateLimitError"
                            else "Agent ประมวลผลไม่สำเร็จ ลองใหม่อีกครั้ง"
                        )
                        yield _sse_pack("error", {"detail": detail})
                        return
            else:
                try:
                    res = await asyncio.to_thread(
                        agent.chat,
                        body.message,
                        _thread(chat_id),
                        eff_allow_web,
                        can_web_search,
                    )
                except TypeError:
                    res = await asyncio.to_thread(agent.chat, body.message, _thread(chat_id))
                accumulated = res.answer
                agent_name = res.agent
                tools_used = res.tools_used
                ask_web = bool(res.ask_web and can_web_search)
                sources = getattr(res, "sources", []) or []
                route_val = getattr(res, "route", "") or _agent_to_route(agent_name, tools_used)
                yield _sse_pack("token", {"delta": accumulated})

            # _persist_assistant(accumulated, agent_name, tools_used, ask_web, sources, False)
            msg_id = _persist_assistant(accumulated, agent_name, tools_used, ask_web, sources, False)
            log.info("web_chat_stream", extra={"fields": {
                "user": user["id"], "agent": agent_name, "tools": tools_used,
                "ms": int((time.perf_counter() - started) * 1000)}})
            yield _sse_pack(
                "done",
                {
                    "chat_id": chat_id,
                    "message_id": msg_id,
                    "title": title,
                    "answer": accumulated,
                    "agent": agent_name,
                    "route": route_val,
                    "tools": tools_used,
                    "ask_web": ask_web,
                    "sources": sources,
                },
            )
        except asyncio.CancelledError:
            cancel_ev.set()
            _persist_assistant(accumulated, agent_name, tools_used, False, sources, True)
            raise
        except Exception:
            cancel_ev.set()
            log.exception("web_chat_stream_error", extra={"fields": {"user": user["id"]}})
            yield _sse_pack("error", {"detail": "Agent ประมวลผลไม่สำเร็จ ลองใหม่อีกครั้ง"})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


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
    request.app.state.agent.reset(_thread(chat_id))
    return {"deleted": chat_id}

class MessageFeedbackRequest(BaseModel):
    rating: int = Field(ge=-1, le=1)  # 1 = ถูกต้อง (👍), -1 = ต้องปรับปรุง (👎), 0 = ยกเลิก
    note: str = Field(default="", max_length=500)


class QaStatusUpdateRequest(BaseModel):
    qa_status: str = Field(pattern="^(pending|resolved)$")


@router.post("/messages/{message_id}/feedback")
def save_message_feedback(
    message_id: int,
    body: MessageFeedbackRequest,
    user: dict = Depends(current_user),
) -> dict:
    """บันทึกผลประเมินคุณภาพคำตอบ (👍/👎 และหมายเหตุ) ของผู้ใช้"""
    ensure_phase2_columns()
    can_manage = int(is_kb_editor_or_admin(user))
    with db() as c:
        row = c.execute(
            "SELECT m.id FROM messages m JOIN chats ch ON ch.id = m.chat_id "
            "WHERE m.id = ? AND m.role = 'assistant' AND (ch.user_id = ? OR ? = 1)",
            (message_id, user["id"], can_manage),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="ไม่พบข้อความนี้")
        next_status = "pending" if body.rating == -1 else "resolved"
        c.execute(
            "UPDATE messages SET rating = ?, feedback_note = ?, qa_status = ? WHERE id = ?",
            (body.rating, body.note.strip(), next_status, message_id),
        )
    return {
        "ok": True,
        "message_id": message_id,
        "rating": body.rating,
        "note": body.note.strip(),
        "qa_status": next_status,
    }


@router.patch("/qa-feedback/{message_id}/status")
def update_qa_feedback_status(
    message_id: int,
    body: QaStatusUpdateRequest,
    user: dict = Depends(current_user),
) -> dict:
    """อัปเดตสถานะการจัดการรายการใน QA Log ([รอตรวจสอบ] <-> [อัปเดตเข้าคลังความรู้แล้ว ✓])"""
    require_kb_editor_or_admin(user)
    ensure_phase2_columns()
    with db() as c:
        cur = c.execute(
            "UPDATE messages SET qa_status = ? WHERE id = ? AND role = 'assistant'",
            (body.qa_status, message_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="ไม่พบรายการประเมินนี้")
    return {"ok": True, "message_id": message_id, "qa_status": body.qa_status}


@router.get("/qa-feedback")
def admin_list_qa_feedback(
    rating_filter: str = "all",
    status_filter: str = "all",
    user: dict = Depends(current_user),
) -> dict:
    """สรุปสถิติความแม่นยำคำตอบและรายการประเมินพร้อมตัวกรอง (สำหรับ Admin และ Knowledge Editor)"""
    require_kb_editor_or_admin(user)
    ensure_phase2_columns()

    rf = (rating_filter or "all").strip().lower()
    sf = (status_filter or "all").strip().lower()

    where_clauses = ["m.role = 'assistant'", "m.rating != 0"]
    params: list = []
    if rf in ("bad", "down", "-1"):
        where_clauses.append("m.rating = -1")
    elif rf in ("good", "up", "1"):
        where_clauses.append("m.rating = 1")

    if sf in ("pending", "resolved"):
        where_clauses.append("COALESCE(m.qa_status, 'pending') = ?")
        params.append(sf)

    where_sql = " AND ".join(where_clauses)

    with db() as c:
        up_cnt = c.execute("SELECT COUNT(*) FROM messages WHERE role='assistant' AND rating = 1").fetchone()[0]
        down_cnt = c.execute("SELECT COUNT(*) FROM messages WHERE role='assistant' AND rating = -1").fetchone()[0]
        pending_down_cnt = c.execute(
            "SELECT COUNT(*) FROM messages WHERE role='assistant' AND rating = -1 "
            "AND COALESCE(qa_status, 'pending') = 'pending'"
        ).fetchone()[0]
        resolved_down_cnt = c.execute(
            "SELECT COUNT(*) FROM messages WHERE role='assistant' AND rating = -1 "
            "AND COALESCE(qa_status, 'pending') = 'resolved'"
        ).fetchone()[0]
        rows = c.execute(
            f"""
            SELECT m.id, m.chat_id, m.content AS answer, m.agent, m.rating, m.feedback_note,
                   COALESCE(m.qa_status, 'pending') AS qa_status, m.created_at,
                   u.username,
                   (SELECT prev.content FROM messages prev
                    WHERE prev.chat_id = m.chat_id AND prev.id < m.id AND prev.role = 'user'
                    ORDER BY prev.id DESC LIMIT 1) AS question
            FROM messages m
            JOIN chats ch ON ch.id = m.chat_id
            JOIN users u ON u.id = ch.user_id
            WHERE {where_sql}
            ORDER BY CASE WHEN m.rating = -1 AND COALESCE(m.qa_status, 'pending') = 'pending' THEN 0 ELSE 1 END ASC,
                     m.rating ASC, m.id DESC
            LIMIT 100
            """,
            params,
        ).fetchall()
    return {
        "good_count": up_cnt,
        "bad_count": down_cnt,
        "pending_bad_count": pending_down_cnt,
        "resolved_bad_count": resolved_down_cnt,
        "items": [dict(r) for r in rows],
    }

# ---------------------------------------------------------------
# Knowledge (รองรับมุมมองแยก Admin / User และแสดงโมเดล Embedding)
# ---------------------------------------------------------------
def _max_upload_bytes() -> int:
    try:
        mb = float(get_env("MAX_UPLOAD_MB", "20") or 20)
    except ValueError:
        mb = 20.0
    return int(mb * 1024 * 1024)


@router.get("/knowledge")
def knowledge_list(request: Request, user: dict = Depends(current_user)) -> dict:
    kb = request.app.state.kb
    ext = get_extended_settings()
    kb_admin_only = bool(ext["kb_admin_only"])
    role_val = _user_role(user)
    is_admin = role_val == "admin"
    can_manage_kb = role_val in ("admin", "editor")

    raw_docs = kb.list_documents()
    docs = []
    for d in raw_docs:
        if can_manage_kb:
            d["can_delete"] = True
            d.pop("owner_id", None)
            docs.append(d)
        else:
            docs.append(
                {
                    "id": d["id"],
                    "filename": d["filename"],
                    "kind": d["kind"],
                    "source_url": d.get("source_url"),
                    "status": d["status"],
                    "created_at": d["created_at"],
                    "can_delete": False,
                }
            )

    crawl_info = kb.get_crawl_state() if can_manage_kb else None
    if isinstance(crawl_info, dict):
        crawl_info = {
            **crawl_info,
            "auto_crawl_enabled": ext["auto_crawl_enabled"],
            "auto_crawl_interval_hours": ext["auto_crawl_interval_hours"],
            "auto_crawl_last_run": ext["auto_crawl_last_run"],
            "auto_crawl_next_run": ext["auto_crawl_next_run"],
        }

    allowed_list = list(ALLOWED)
    return {
        "documents": docs,
        "extensions": allowed_list,
        "allowed_exts": allowed_list,
        "max_mb": round(_max_upload_bytes() / 1048576, 3),
        "role": role_val,
        "is_admin": is_admin,
        "can_manage_kb": can_manage_kb,
        "kb_admin_only": kb_admin_only,
        "can_upload": can_manage_kb or not kb_admin_only,
        "crawl": crawl_info,
    }

class CrawlDomainsRequest(BaseModel):
    domains: list[str] = Field(default_factory=list, max_length=20)

class CrawlTriggerRequest(BaseModel):
    base_url: str = Field(default="https://www.phuket-vichit.go.th", max_length=200)
    seed_paths: list[str] = Field(default_factory=list, max_length=20)
    max_pages: int = Field(default=40, ge=5, le=100)
    use_sitemap: bool = True
    download_attachments: bool = True

class AutoCrawlScheduleRequest(BaseModel):
    auto_crawl_enabled: bool = False
    auto_crawl_interval_hours: int = Field(default=24, ge=1, le=720)

@router.put("/knowledge/autocrawl-schedule")
def knowledge_update_autocrawl_schedule(
    body: AutoCrawlScheduleRequest,
    user: dict = Depends(current_user),
) -> dict:
    """บันทึกตารางเวลา Auto-Crawl (อนุญาตทั้ง Admin และ Knowledge Editor)"""
    require_kb_editor_or_admin(user)
    next_run = int(time.time()) + int(body.auto_crawl_interval_hours) * 3600 if body.auto_crawl_enabled else None
    updated = save_extended_settings(
        {
            "auto_crawl_enabled": bool(body.auto_crawl_enabled),
            "auto_crawl_interval_hours": int(body.auto_crawl_interval_hours),
            "auto_crawl_next_run": next_run,
        }
    )
    return {
        "auto_crawl_enabled": updated["auto_crawl_enabled"],
        "auto_crawl_interval_hours": updated["auto_crawl_interval_hours"],
        "auto_crawl_last_run": updated["auto_crawl_last_run"],
        "auto_crawl_next_run": updated["auto_crawl_next_run"],
    }


@router.put("/knowledge/domains")
def knowledge_set_domains(
    body: CrawlDomainsRequest,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    require_kb_editor_or_admin(user)
    domains = request.app.state.kb.set_crawl_domains(body.domains)
    return {"domains": domains}


@router.post("/knowledge/crawl")
def knowledge_crawl(
    body: CrawlTriggerRequest,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    require_kb_editor_or_admin(user)
    kb = request.app.state.kb
    state = kb.get_crawl_state()
    if (state.get("status") or {}).get("state") == "running":
        raise HTTPException(status_code=409, detail="กำลังดึงข้อมูลจากเว็บอยู่ กรุณารอให้เสร็จก่อน")

    clean_seeds = tuple(s.strip() for s in body.seed_paths if s and s.strip()) or None
    target_urls = (
        [f"https://{d}" if not d.startswith("http") else d for d in (state.get("domains") or [])]
        if body.base_url == "__ALL_DOMAINS__"
        else [body.base_url]
    )

    def _run_and_sync():
        for u in target_urls:
            kb.run_crawl(
                owner_id=user["id"],
                base_url=u,
                seed_paths=clean_seeds,
                max_pages=body.max_pages,
                use_sitemap=body.use_sitemap,
                download_attachments=body.download_attachments,
            )
        save_extended_settings({"auto_crawl_last_run": int(time.time())})
        _sync_fts_from_kb(kb)


    threading.Thread(target=_run_and_sync, daemon=True, name="web-crawler").start()
    blocked_cnt = len(state.get("blocked_pdfs") or [])
    return {
        "started": True,
        "base_url": body.base_url,
        "added": 0,
        "skipped_unchanged": 0,
        "blocked_count": blocked_cnt,
    }


def _handle_kb_upload(request: Request, file: UploadFile, user: dict) -> dict:
    ext_cfg = get_extended_settings()
    if ext_cfg["kb_admin_only"] and not is_kb_editor_or_admin(user):
        raise HTTPException(
            status_code=403,
            detail="เฉพาะผู้ดูแลระบบ (Admin) หรือผู้ดูแลคลังความรู้ (Knowledge Editor) อัปโหลดเอกสารได้",
        )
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

    def _delayed_fts_sync():
        for _ in range(20):
            time.sleep(1.5)
            d = kb.get_document(doc_id)
            if not d or d.get("status") in ("ready", "failed"):
                break
        _sync_fts_from_kb(kb)

    threading.Thread(target=_delayed_fts_sync, daemon=True).start()
    log.info("kb_upload", extra={"fields": {"user": user["id"], "ext": ext, "bytes": size}})
    return {"id": doc_id, "status": "processing"}


@router.post("/knowledge")
def knowledge_upload(request: Request, file: UploadFile = File(...),
                     user: dict = Depends(current_user)) -> dict:
    return _handle_kb_upload(request, file, user)


@router.post("/knowledge/upload")
def knowledge_upload_alias(request: Request, file: UploadFile = File(...),
                           user: dict = Depends(current_user)) -> dict:
    return _handle_kb_upload(request, file, user)


@router.delete("/knowledge/{doc_id}")
def knowledge_delete(doc_id: str, request: Request, user: dict = Depends(current_user)) -> dict:
    kb = request.app.state.kb
    ext_cfg = get_extended_settings()
    doc = kb.get_document(doc_id) if re.fullmatch(CHAT_ID_PATTERN, doc_id) else None
    if not doc:
        raise HTTPException(status_code=404, detail="ไม่พบเอกสารนี้")
    can_manage = is_kb_editor_or_admin(user)
    if ext_cfg["kb_admin_only"] and not can_manage:
        raise HTTPException(
            status_code=403,
            detail="เฉพาะผู้ดูแลระบบ (Admin) หรือผู้ดูแลคลังความรู้ (Knowledge Editor) ลบเอกสารได้",
        )
    if doc["owner_id"] != user["id"] and not can_manage:
        raise HTTPException(status_code=403, detail="ลบได้เฉพาะเอกสารที่คุณอัปโหลด")
    if doc["status"] == "processing":
        raise HTTPException(status_code=409, detail="เอกสารกำลังประมวลผล กรุณารอให้เสร็จก่อน")
    kb.delete_document(doc_id)
    delete_doc_from_fts(doc_id)
    return {"deleted": doc_id}

@router.get("/knowledge/{doc_id}/file")
def knowledge_open_original_file(
    doc_id: str,
    request: Request,
    download: bool = False,
    user: dict = Depends(current_user),
):
    """เปิดดูหรือดาวน์โหลดไฟล์ต้นฉบับที่เก็บไว้ในคลังความรู้ (Admin และ Knowledge Editor)"""
    require_kb_editor_or_admin(user)
    import mimetypes
    from urllib.parse import quote


    kb = request.app.state.kb
    doc = kb.get_document(doc_id) if re.fullmatch(CHAT_ID_PATTERN, doc_id) else None
    if not doc or not doc.get("stored_path") or not os.path.isfile(doc["stored_path"]):
        raise HTTPException(status_code=404, detail="ไม่พบไฟล์ต้นฉบับบนเซิร์ฟเวอร์")

    stored_path = doc["stored_path"]
    filename = doc["filename"] or "document"
    ext = os.path.splitext(stored_path)[1].lower()

    mime_map = {
        ".pdf": "application/pdf",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".txt": "text/plain; charset=utf-8",
        ".md": "text/plain; charset=utf-8",
        ".markdown": "text/plain; charset=utf-8",
        ".csv": "text/csv; charset=utf-8",
    }
    media_type = mime_map.get(ext) or mimetypes.guess_type(filename)[0] or "application/octet-stream"
    inline_allowed = ext in (".pdf", ".png", ".jpg", ".jpeg", ".webp", ".txt", ".md", ".markdown") and not download
    disp_type = "inline" if inline_allowed else "attachment"
    encoded_name = quote(filename)

    headers = {
        "Content-Disposition": f"{disp_type}; filename*=UTF-8''{encoded_name}",
        "X-Content-Type-Options": "nosniff",
    }
    return FileResponse(stored_path, media_type=media_type, headers=headers)


@router.get("/knowledge/{doc_id}/inspect")
def knowledge_inspect_document(
    doc_id: str,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    """ดูข้อความที่สกัดได้จาก OCR รายชิ้น (Chunks) พร้อมผลตรวจสุขภาพข้อมูล"""
    require_kb_editor_or_admin(user)
    kb = request.app.state.kb
    info = kb.inspect_document_chunks(doc_id) if re.fullmatch(CHAT_ID_PATTERN, doc_id) else None
    if not info:
        raise HTTPException(status_code=404, detail="ไม่พบเอกสารนี้")
    return info


class CuratedWebToKbRequest(BaseModel):
    title: str = Field(default="", max_length=160)
    question: str = Field(default="", max_length=1000)
    content: str = Field(min_length=5, max_length=30000)
    source_url: str = Field(min_length=2, max_length=500)
    retrieved_date: str = Field(min_length=4, max_length=40)


@router.post("/knowledge/from-curated-text")
def knowledge_add_from_curated_text(
    body: CuratedWebToKbRequest,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    """บันทึกข้อมูลที่คัดกรองจากการค้นเว็บเข้าสู่คลังความรู้ พร้อมประทับแหล่งที่มาและวันที่ได้มา"""
    require_kb_editor_or_admin(user)
    import io

    wait = request.app.state.limiter.check(f"upload:{user['id']}")
    if wait:
        raise HTTPException(
            status_code=429,
            detail="บันทึกข้อมูลถี่เกินกำหนด กรุณารอสักครู่",
            headers={"Retry-After": str(wait)},
        )

    clean_src = body.source_url.strip()
    clean_date = body.retrieved_date.strip()
    clean_body = body.content.strip()
    clean_q = body.question.strip()
    if not clean_src:
        raise HTTPException(status_code=422, detail="กรุณาระบุแหล่งที่มาหรือ URL อ้างอิง")
    if not clean_date:
        raise HTTPException(status_code=422, detail="กรุณาระบุวันที่ได้มาของข้อมูล")
    if not clean_body:
        raise HTTPException(status_code=422, detail="เนื้อหาที่จะบันทึกเข้าคลังความรู้ต้องไม่ว่างเปล่า")

    kb = request.app.state.kb
    if kb.count() >= int(get_env("MAX_DOCS", "200") or 200):
        raise HTTPException(status_code=409, detail="จำนวนเอกสารในคลังเต็ม กรุณาลบเอกสารที่ไม่ใช้ก่อน")

    curator_name = _format_full_name(user.get("first_name"), user.get("last_name")) or user["username"]
    raw_title = (body.title or clean_q or "ข้อมูลคัดกรองจากเว็บ").strip()
    safe_stem = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", raw_title).strip()[:70] or "curated_web_knowledge"
    filename = clean_filename(f"{safe_stem}.md")
    if not filename.lower().endswith((".md", ".txt")):
        filename = f"{filename}.md"

    header_stamp = f"[แหล่งที่มาอ้างอิง: {clean_src} | วันที่ได้มา: {clean_date} | ผู้คัดกรอง: {curator_name}]"
    doc_lines = [header_stamp, ""]
    if clean_q:
        doc_lines.append(f"# หัวข้อ / คำถาม: {clean_q}")
        doc_lines.append("")
    doc_lines.append(clean_body)
    doc_lines.append("")
    doc_lines.append(f"แหล่งที่มาอ้างอิง: {clean_src}")
    doc_lines.append(f"วันที่ได้มาของข้อมูล: {clean_date}")
    full_text = "\n".join(doc_lines).strip() + "\n"

    bio = io.BytesIO(full_text.encode("utf-8"))
    ext = os.path.splitext(filename)[1].lower() or ".md"
    try:
        path, size, digest = kb.save_upload(bio, ext, _max_upload_bytes())
    except UploadTooLarge:
        raise HTTPException(status_code=413, detail="เนื้อหามีขนาดใหญ่เกินกำหนด")

    dup = kb.find_duplicate(digest)
    if dup:
        try:
            os.remove(path)
        except OSError:
            pass
        raise HTTPException(status_code=409, detail=f'มีข้อมูลเนื้อหาเดียวกันอยู่ในคลังความรู้แล้ว ("{dup}")')

    doc_id = kb.add_file(
        owner_id=user["id"],
        filename=filename,
        stored_path=path,
        size=size,
        sha256=digest,
    )

    http_url = clean_src if re.match(r"^https?://", clean_src, re.I) else None
    note_txt = f"คัดกรองจากเว็บ ({clean_date})"
    try:
        with db() as c:
            if http_url:
                c.execute(
                    "UPDATE documents SET source_url = ?, note = COALESCE(note, ?) WHERE id = ?",
                    (http_url, note_txt, doc_id),
                )
            else:
                c.execute(
                    "UPDATE documents SET note = COALESCE(note, ?) WHERE id = ?",
                    (f"{note_txt} · {clean_src[:80]}", doc_id),
                )
    except sqlite3.Error:
        pass

    def _delayed_fts_sync():
        for _ in range(20):
            time.sleep(1.0)
            d = kb.get_document(doc_id)
            if not d or d.get("status") in ("ready", "failed"):
                break
        _sync_fts_from_kb(kb)

    threading.Thread(target=_delayed_fts_sync, daemon=True, name="curated-fts-sync").start()
    log.info("kb_curated_from_web", extra={"fields": {"user": user["id"], "doc_id": doc_id, "bytes": size}})
    return {"id": doc_id, "filename": filename, "status": "processing"}


# ---------------------------------------------------------------
# Settings & Connections Management (รวม Tavily + Custom Gateways + SMTP)
# ---------------------------------------------------------------
class SettingsUpdateRequest(BaseModel):
    llm_provider: str = "groq"
    groq_model: str = "openai/gpt-oss-20b"
    gemini_model: str = "gemini-2.5-flash"
    matcha_model: str = "gpt-4o-mini"
    openrouter_model: str = "openai/gpt-4o-mini"
    custom_base_url: str = "http://localhost:11434/v1"
    custom_model: str = "gpt-4o-mini"
    dynamic_llm_model: str | None = None
    temperature: float = 0.1
    embedding_provider: str = "huggingface"
    hf_embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    gemini_embedding_model: str = "models/gemini-embedding-001"
    matcha_embedding_model: str = "Qwen3-Embedding-4B"
    openrouter_embedding_model: str = "openai/text-embedding-3-small"
    custom_embedding_model: str = "bge-m3"
    dynamic_embedding_model: str | None = None
    chunk_size: int = 500
    chunk_overlap: int = 50
    top_k: int = 4
    kb_max_distance: float = 0.67
    search_mode: str = Field(default="hybrid", pattern="^(hybrid|vector|keyword)$")
    hybrid_alpha: float = Field(default=0.65, ge=0.0, le=1.0)
    ocr_provider: str = Field(default="openthai", pattern="^(tesseract|openthai|vision)$")
    ocr_vision_model: str = "ict-vllm/typhoon-ocr-1-5"
    search_allowed_domains: str = ""
    crawl_domains: list[str] = Field(default_factory=list)
    allow_registration: bool | None = None
    kb_admin_only: bool | None = None
    require_admin_approval: bool | None = None
    auto_crawl_enabled: bool | None = None
    auto_crawl_interval_hours: int | None = Field(default=None, ge=1, le=720)
    auto_crawl_next_run: int | None = None
    smtp_host: str | None = None
    smtp_port: int | None = None
    smtp_user: str | None = None
    smtp_pass: str | None = None
    smtp_from: str | None = None
    admin_notify_email: str | None = None


class TableNarrativeRequest(BaseModel):
    narrative: list[str] | None = None
    text_columns: list[str] | None = None


def _safe_ext_view() -> dict:
    ext = get_extended_settings()
    ext.pop("smtp_pass", None)
    return ext


@router.get("/settings")
def settings_get(request: Request, user: dict = Depends(current_user)) -> dict:
    require_kb_editor_or_admin(user)
    base_view = request.app.state.kb.get_settings_view()
    if _user_role(user) != "admin":
        # Knowledge Editor เห็นเฉพาะโครงสร้างตาราง SQL / Data Dictionary เท่านั้น (ซ่อน Connections และค่าโมเดลทั้งหมด)
        return {
            "role": "editor",
            "editor_limited": True,
            "tables": base_view.get("tables") or [],
        }
    return {**base_view, **_safe_ext_view(), "role": "admin", "editor_limited": False}


@router.put("/settings")
def settings_update(
    body: SettingsUpdateRequest,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    kb = request.app.state.kb
    payload = body.model_dump()

    ext_updates: dict = {
        "search_mode": payload.pop("search_mode", "hybrid"),
        "hybrid_alpha": payload.pop("hybrid_alpha", 0.65),
    }
    for opt_key in (
        "allow_registration",
        "kb_admin_only",
        "require_admin_approval",
        "auto_crawl_enabled",
        "auto_crawl_interval_hours",
        "auto_crawl_next_run",
        "smtp_host",
        "smtp_port",
        "smtp_user",
        "smtp_pass",
        "smtp_from",
        "admin_notify_email",
    ):
        val = payload.pop(opt_key, None)
        if val is not None:
            ext_updates[opt_key] = val

    if ext_updates.get("auto_crawl_enabled") and not ext_updates.get("auto_crawl_next_run"):
        hrs = int(ext_updates.get("auto_crawl_interval_hours") or get_extended_settings().get("auto_crawl_interval_hours") or 24)
        ext_updates["auto_crawl_next_run"] = int(time.time()) + hrs * 3600

    try:
        view = kb.update_settings(payload)
        save_extended_settings(ext_updates)
        _sync_fts_from_kb(kb)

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
    return {**view, **_safe_ext_view()}


@router.post("/settings/rebuild")
def settings_rebuild(request: Request, user: dict = Depends(current_user)) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    kb = request.app.state.kb
    count = kb.rebuild_online()
    threading.Thread(target=lambda: (time.sleep(3), _sync_fts_from_kb(kb)), daemon=True).start()
    return {"rebuilding": count, "queued": count}


@router.put("/settings/tables/{table_name}")
def settings_table_narrative(
    table_name: str,
    body: TableNarrativeRequest,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    require_kb_editor_or_admin(user)
    cols = body.text_columns if body.text_columns is not None else (body.narrative or [])
    try:
        return request.app.state.kb.update_table_narrative(table_name, cols)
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
    dynamic_llm_model: str | None = None
    embedding_provider: str | None = None
    hf_embedding_model: str | None = None
    matcha_embedding_model: str | None = None
    openrouter_embedding_model: str | None = None
    gemini_embedding_model: str | None = None
    custom_embedding_model: str | None = None
    dynamic_embedding_model: str | None = None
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
    name: str | None = None
    default_model: str | None = None
    auth_header: str | None = None
    resource_id: str | None = None


class CustomConnectionCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    url: str = Field(min_length=4, max_length=300)
    api_key: str = ""
    api_type: str = "OpenAI-Compatible Gateway"
    category: str = Field(default="llm", pattern="^(llm|embedding|web_search|data_api)$")
    default_model: str = ""
    auth_header: str = ""
    resource_id: str = ""


class SingleConnectionTestRequest(BaseModel):
    conn_id: str = ""
    category: str = Field(default="llm", pattern="^(llm|embedding|web_search|data_api)$")
    url: str = ""
    api_key: str = ""
    model: str = ""
    auth_header: str = ""
    resource_id: str = ""


@router.post("/settings/connections/test")
def settings_test_single_connection(
    body: SingleConnectionTestRequest,
    user: dict = Depends(current_user),
) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    from providers import test_single_connection
    try:
        return test_single_connection(body.model_dump())
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"เชื่อมต่อไม่สำเร็จ: {e}")


@router.post("/settings/connections")
def settings_add_connection(
    body: CustomConnectionCreateRequest,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    require_admin(user)
    new_id = "gw_" + uuid.uuid4().hex[:8]
    default_api_type = {
        "llm": "OpenAI-Compatible LLM Gateway",
        "embedding": "OpenAI-Compatible Embedding Gateway",
        "web_search": "Web Search / Crawling API",
        "data_api": f"Data API (GET Header: {body.auth_header or 'api-key'})",
    }.get(body.category, body.api_type.strip())
    upsert_api_connection(
        new_id,
        name=body.name.strip(),
        category=body.category,
        url=body.url.strip(),
        api_key=body.api_key.strip(),
        api_type=default_api_type,
        default_model=body.default_model.strip(),
        auth_header=body.auth_header.strip(),
        resource_id=body.resource_id.strip(),
    )
    view = request.app.state.kb.get_settings_view()
    return {**view, **_safe_ext_view()}

@router.put("/settings/connections/{conn_id}")
def settings_update_connection(
    conn_id: str,
    body: ConnectionEditRequest,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    kb = request.app.state.kb
    try:
        import inspect
        sig = inspect.signature(kb.update_connection)
        extra_kwargs = {}
        for k, v in (
            ("name", body.name),
            ("default_model", body.default_model),
            ("auth_header", body.auth_header),
            ("resource_id", body.resource_id),
        ):
            if k in sig.parameters or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            ):
                extra_kwargs[k] = v

        view = kb.update_connection(conn_id, body.url, body.api_key, **extra_kwargs)

        # รีเฟรช Agent อัตโนมัติทันทีหลังบันทึก API Key สำเร็จ
        try:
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
                old_agent.close()
        except Exception as agent_exc:
            log.warning("agent_reload_after_conn_save_skipped", extra={"fields": {"err": str(agent_exc)}})

        return {**view, **_safe_ext_view()}
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        log.exception("settings_update_connection_failed")
        raise HTTPException(status_code=500, detail=f"บันทึกการเชื่อมต่อไม่สำเร็จ: {type(e).__name__}: {e}")

@router.delete("/settings/connections/{conn_id}")
def settings_delete_connection(
    conn_id: str,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    require_admin(user)
    clean_id = (conn_id or "").strip().lower()
    target = get_api_connection(clean_id, include_secret=False)
    if not target:
        raise HTTPException(status_code=404, detail="ไม่พบรายการเชื่อมต่อนี้")

    active_llm = (get_env("LLM_PROVIDER", "groq") or "groq").strip().lower()
    active_emb = (get_env("EMBEDDING_PROVIDER", "huggingface") or "huggingface").strip().lower()
    active_emb_base = active_emb[4:] if active_emb.startswith("emb_") else active_emb
    clean_base = clean_id[4:] if clean_id.startswith("emb_") else clean_id

    if target.get("category") == "llm" and clean_id == active_llm:
        raise HTTPException(
            status_code=409,
            detail=f"ไม่สามารถลบ '{target['name']}' ได้ เนื่องจากกำลังถูกตั้งเป็น Active LLM Provider หลักอยู่ในขณะนี้ กรุณาสลับไปใช้ผู้ให้บริการอื่นในแท็บ Models ก่อนลบ",
        )
    if target.get("category") == "embedding" and (clean_id == active_emb or clean_base == active_emb_base):
        raise HTTPException(
            status_code=409,
            detail=f"ไม่สามารถลบ '{target['name']}' ได้ เนื่องจากกำลังถูกตั้งเป็น Embedding Provider หลักอยู่ในขณะนี้ กรุณาสลับไปใช้ตัวอื่นในแท็บ Models ก่อนลบ",
        )

    delete_api_connection(clean_id)
    view = request.app.state.kb.get_settings_view()
    return {**view, **_safe_ext_view()}


class SmtpTestRequest(BaseModel):
    to_email: str = Field(min_length=3, max_length=120)


@router.post("/settings/test-smtp")
def settings_test_smtp(body: SmtpTestRequest, user: dict = Depends(current_user)) -> dict:
    if not user["is_admin"]:
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    ok, msg = send_system_email(
        body.to_email.strip(),
        "[AI Agent] ทดสอบการส่งอีเมลแจ้งเตือนระบบอนุมัติผู้ใช้",
        "อีเมลฉบับนี้ส่งจากระบบ AI Agent เพื่อยืนยันว่าการตั้งค่า SMTP (Google App Password) ใช้งานได้ปกติครับ",
    )
    if not ok:
        raise HTTPException(status_code=502, detail=msg)
    return {"ok": True, "message": msg}


# ---------------------------------------------------------------
# Users Management (ชื่อ-นามสกุล + ตรวจอีเมลซ้ำ + อนุมัติสิทธิ์และส่งอีเมลแจ้งผล)
# ---------------------------------------------------------------
class AdminCreateUserRequest(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    first_name: str = Field(default="", max_length=80)
    last_name: str = Field(default="", max_length=80)
    email: str = Field(default="", max_length=120)
    password: str = Field(min_length=8, max_length=128)
    role: str | None = Field(default=None, pattern="^(admin|editor|user)$")
    is_admin: bool = False


class AdminUpdateUserRequest(BaseModel):
    username: str | None = Field(default=None, pattern=USERNAME_PATTERN)
    first_name: str | None = Field(default=None, max_length=80)
    last_name: str | None = Field(default=None, max_length=80)
    email: str | None = Field(default=None, max_length=120)
    role: str | None = Field(default=None, pattern="^(admin|editor|user)$")
    is_admin: bool | None = None
    is_approved: bool | None = None
    new_password: str | None = Field(default=None, max_length=128)
    sign_out_all: bool = False


@router.get("/users")
def admin_list_users(user: dict = Depends(current_user)) -> dict:
    require_admin(user)
    from db import ensure_branding_and_avatar_schema
    ensure_phase2_columns()
    ensure_branding_and_avatar_schema()
    ext = get_extended_settings()
    with db() as c:
        rows = c.execute(
            "SELECT id, username, COALESCE(first_name, '') AS first_name, "
            "COALESCE(last_name, '') AS last_name, COALESCE(email, '') AS email, "
            "COALESCE(avatar_url, '') AS avatar_url, is_admin, COALESCE(role, 'user') AS role, "
            "COALESCE(is_approved, 1) AS is_approved, COALESCE(approval_token, '') AS approval_token, "
            "COALESCE(last_active, created_at) AS last_active, created_at "
            "FROM users ORDER BY is_approved ASC, id ASC"
        ).fetchall()
    users_out = []
    for r in rows:
        eff_role = normalize_user_role("admin" if r["is_admin"] else r["role"], r["is_admin"])
        users_out.append(
            {
                "id": r["id"],
                "username": r["username"],
                "first_name": r["first_name"],
                "last_name": r["last_name"],
                "full_name": _format_full_name(r["first_name"], r["last_name"]),
                "email": r["email"],
                "avatar_url": r["avatar_url"],
                "role": eff_role,
                "is_admin": eff_role == "admin",
                "is_approved": bool(r["is_approved"]),
                "approval_token": r["approval_token"],
                "last_active": r["last_active"],
                "created_at": r["created_at"],
            }
        )
    return {
        "allow_registration": ext["allow_registration"],
        "kb_admin_only": ext["kb_admin_only"],
        "require_admin_approval": ext["require_admin_approval"],
        "users": users_out,
    }


@router.post("/users")
def admin_create_user(body: AdminCreateUserRequest, request: Request, user: dict = Depends(current_user)) -> dict:
    require_admin(user)
    ensure_phase2_columns()
    now = time.time()
    pw_hash = hash_password(body.password)
    clean_first = body.first_name.strip()
    clean_last = body.last_name.strip()
    clean_email = body.email.strip().lower()
    eff_role = normalize_user_role(body.role, body.is_admin)
    eff_is_admin = int(eff_role == "admin")

    if clean_email and not EMAIL_SIMPLE_RE.match(clean_email):
        raise HTTPException(status_code=422, detail="รูปแบบอีเมลไม่ถูกต้อง")

    with db() as c:
        if clean_email and email_exists(clean_email, conn=c):
            raise HTTPException(status_code=409, detail="อีเมลนี้มีอยู่ในระบบแล้ว กรุณาใช้อีเมลอื่น")
        try:
            cur = c.execute(
                "INSERT INTO users (username, first_name, last_name, password_hash, "
                "is_admin, role, is_approved, email, last_active, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 1, ?, 0, ?)",
                (
                    body.username.strip(),
                    clean_first,
                    clean_last,
                    pw_hash,
                    eff_is_admin,
                    eff_role,
                    clean_email,
                    now,
                ),
            )
            uid = cur.lastrowid
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=409, detail="ชื่อผู้ใช้หรืออีเมลนี้มีอยู่ในระบบแล้ว")

    disp_name = _format_full_name(clean_first, clean_last) or body.username
    if clean_email:
        base_url = str(request.base_url).rstrip("/")
        threading.Thread(
            target=send_system_email,
            args=(
                clean_email,
                "[AI Agent] บัญชีผู้ใช้งานของคุณพร้อมใช้งานแล้ว",
                f"สวัสดีคุณ {disp_name},\n\n"
                f"ผู้ดูแลระบบได้สร้างและอนุมัติบัญชีของคุณ (ชื่อผู้ใช้: {body.username}) เรียบร้อยแล้ว\n"
                f"สามารถเข้าใช้งานได้ที่: {base_url}",
            ),
            daemon=True,
        ).start()
    return {
        "id": uid,
        "username": body.username,
        "first_name": clean_first,
        "last_name": clean_last,
        "full_name": _format_full_name(clean_first, clean_last),
        "email": clean_email,
        "role": eff_role,
        "is_admin": bool(eff_is_admin),
        "is_approved": True,
    }


@router.patch("/users/{target_id}")
def admin_update_user(
    target_id: int,
    body: AdminUpdateUserRequest,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    require_admin(user)
    ensure_phase2_columns()
    email_to_notify = None
    username_to_notify = ""
    fullname_to_notify = ""

    with db() as c:
        target = c.execute(
            "SELECT id, username, COALESCE(first_name, '') AS first_name, "
            "COALESCE(last_name, '') AS last_name, COALESCE(email, '') AS email, "
            "is_admin, COALESCE(role, 'user') AS role, COALESCE(is_approved, 1) AS is_approved "
            "FROM users WHERE id = ?",
            (target_id,),
        ).fetchone()
        if not target:
            raise HTTPException(status_code=404, detail="ไม่พบผู้ใช้นี้")

        cur_role = normalize_user_role("admin" if target["is_admin"] else target["role"], target["is_admin"])
        next_role: str | None = None
        if body.role is not None:
            next_role = normalize_user_role(body.role, None)
        elif body.is_admin is not None:
            next_role = "admin" if body.is_admin else "user"

        if next_role is not None and next_role != "admin" and cur_role == "admin":
            admin_count = c.execute(
                "SELECT COUNT(*) FROM users WHERE is_admin = 1 OR role = 'admin'"
            ).fetchone()[0]
            if admin_count <= 1:
                raise HTTPException(status_code=409, detail="ไม่สามารถถอดสิทธิ์ผู้ดูแลระบบคนสุดท้ายได้")

        if body.email is not None:
            clean_email = body.email.strip().lower()
            if clean_email and not EMAIL_SIMPLE_RE.match(clean_email):
                raise HTTPException(status_code=422, detail="รูปแบบอีเมลไม่ถูกต้อง")
            if clean_email and email_exists(clean_email, exclude_user_id=target_id, conn=c):
                raise HTTPException(status_code=409, detail="อีเมลนี้ถูกใช้โดยบัญชีอื่นแล้ว กรุณาใช้อีเมลอื่น")
            c.execute("UPDATE users SET email = ? WHERE id = ?", (clean_email, target_id))

        if body.username and body.username != target["username"]:
            try:
                c.execute("UPDATE users SET username = ? WHERE id = ?", (body.username.strip(), target_id))
            except sqlite3.IntegrityError:
                raise HTTPException(status_code=409, detail="ชื่อผู้ใช้นี้ถูกใช้แล้ว")

        if body.first_name is not None:
            c.execute("UPDATE users SET first_name = ? WHERE id = ?", (body.first_name.strip(), target_id))

        if body.last_name is not None:
            c.execute("UPDATE users SET last_name = ? WHERE id = ?", (body.last_name.strip(), target_id))

        if next_role is not None:
            c.execute(
                "UPDATE users SET role = ?, is_admin = ? WHERE id = ?",
                (next_role, int(next_role == "admin"), target_id),
            )

        if body.is_approved is not None:
            was_approved = bool(target["is_approved"])
            c.execute(
                "UPDATE users SET is_approved = ?, approval_token = NULL WHERE id = ?",
                (int(body.is_approved), target_id),
            )
            if body.is_approved and not was_approved:
                updated_row = c.execute(
                    "SELECT username, COALESCE(first_name, '') AS first_name, "
                    "COALESCE(last_name, '') AS last_name, COALESCE(email, '') AS email "
                    "FROM users WHERE id = ?",
                    (target_id,),
                ).fetchone()
                if updated_row and updated_row["email"]:
                    email_to_notify = updated_row["email"]
                    username_to_notify = updated_row["username"]
                    fullname_to_notify = _format_full_name(updated_row["first_name"], updated_row["last_name"])

        if body.new_password:
            if len(body.new_password) < 8:
                raise HTTPException(status_code=422, detail="รหัสผ่านใหม่ต้องมีอย่างน้อย 8 ตัวอักษร")
            c.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(body.new_password), target_id))

        if body.sign_out_all or body.is_approved is False:
            c.execute("DELETE FROM login_sessions WHERE user_id = ?", (target_id,))

    email_sent = False
    if email_to_notify:
        base_url = str(request.base_url).rstrip("/")
        disp = fullname_to_notify or username_to_notify
        email_sent, _ = send_system_email(
            email_to_notify,
            "[AI Agent] บัญชีผู้ใช้งานของคุณได้รับการอนุมัติแล้ว",
            f"สวัสดีคุณ {disp},\n\n"
            f"ผู้ดูแลระบบ (Admin) ได้อนุมัติบัญชีผู้ใช้งาน ({username_to_notify}) ของคุณเรียบร้อยแล้ว\n"
            f"คุณสามารถเข้าสู่ระบบเพื่อใช้งานได้ทันทีที่: {base_url}\n",
        )

    return {"ok": True, "id": target_id, "email_sent": email_sent}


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

# ---------- API คำอธิบายความหมายคอลัมน์ตาราง (Data Dictionary) ----------
class TableColumnDescRequest(BaseModel):
    descriptions: dict[str, str] = {}


@router.get("/settings/table-descriptions")
def settings_get_table_descriptions(user: dict = Depends(current_user)):
    require_kb_editor_or_admin(user)
    from db import get_table_column_descriptions
    return get_table_column_descriptions()


@router.put("/settings/tables/{table_name}/descriptions")
def settings_save_table_descriptions(
    table_name: str,
    body: TableColumnDescRequest,
    user: dict = Depends(current_user),
):
    require_kb_editor_or_admin(user)
    from db import get_table_column_descriptions, set_table_column_descriptions
    set_table_column_descriptions(table_name, body.descriptions or {})
    return {"ok": True, "descriptions": get_table_column_descriptions(table_name)}

# ---------- API ตั้งค่าชื่อระบบ/โลโก้ (Admin) และรูปโปรไฟล์ผู้ใช้ (บันทึกเป็นไฟล์จริงผ่าน CSP 100%) ----------
AVATAR_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "avatars")
os.makedirs(AVATAR_DIR, exist_ok=True)


class BrandingUpdateRequest(BaseModel):
    app_name: str = "AI Agent"
    app_icon: str = "✦"


class MyProfileUpdateRequest(BaseModel):
    avatar_url: str | None = None
    current_password: str | None = None
    new_password: str | None = None


@router.get("/avatars/{filename}")
def serve_avatar_file(filename: str):
    from fastapi.responses import FileResponse
    safe_name = os.path.basename(filename)
    full_path = os.path.join(AVATAR_DIR, safe_name)
    if not os.path.isfile(full_path):
        raise HTTPException(status_code=404, detail="ไม่พบรูปภาพ")
    return FileResponse(full_path, headers={"Cache-Control": "no-cache"})


@router.post("/upload-avatar")
async def upload_avatar_image(
    kind: str = "user",
    file: UploadFile = File(...),
    user: dict = Depends(current_user),
):
    if kind == "brand" and not user.get("is_admin"):
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    raw = await file.read()
    if not raw or len(raw) > 10 * 1024 * 1024:
        raise HTTPException(status_code=422, detail="ไฟล์รูปภาพต้องมีขนาดไม่เกิน 10 MB")
    try:
        import io
        from PIL import Image, ImageOps
        with Image.open(io.BytesIO(raw)) as img:
            img = ImageOps.exif_transpose(img).convert("RGBA")
            w, h = img.size
            side = min(w, h)
            left = (w - side) // 2
            top = (h - side) // 2
            img = img.crop((left, top, left + side, top + side)).resize((160, 160), Image.LANCZOS)
            fname = f"brand_{ int(time.time()) }.png" if kind == "brand" else f"user_{user['id']}_{ int(time.time()) }.png"
            out_path = os.path.join(AVATAR_DIR, fname)
            img.save(out_path, format="PNG", optimize=True)
        return {"url": f"/web/avatars/{fname}"}
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"ไฟล์รูปภาพไม่ถูกต้องหรือเปิดอ่านไม่ได้ ({e})")


@router.get("/branding")
def get_public_branding():
    from db import ensure_branding_and_avatar_schema, get_branding_config
    ensure_branding_and_avatar_schema()
    return get_branding_config()


@router.put("/settings/branding")
def update_system_branding(body: BrandingUpdateRequest, user: dict = Depends(current_user)):
    if not user.get("is_admin"):
        raise HTTPException(status_code=403, detail="เฉพาะผู้ดูแลระบบเท่านั้น")
    from db import save_branding_config
    try:
        return save_branding_config(body.app_name, body.app_icon)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/me/profile")
def get_my_profile(user: dict = Depends(current_user)):
    from db import ensure_branding_and_avatar_schema
    ensure_branding_and_avatar_schema()
    ensure_phase2_columns()
    with db() as c:
        row = c.execute(
            "SELECT id, username, COALESCE(first_name, '') AS first_name, "
            "COALESCE(last_name, '') AS last_name, COALESCE(email, '') AS email, "
            "COALESCE(avatar_url, '') AS avatar_url, is_admin, COALESCE(role, 'user') AS role "
            "FROM users WHERE id = ?",
            (user["id"],),
        ).fetchone()
    if not row:
        return {}
    out = dict(row)
    eff_role = normalize_user_role("admin" if out["is_admin"] else out.get("role"), out["is_admin"])
    out["role"] = eff_role
    out["is_admin"] = eff_role == "admin"
    return out


def _check_old_pw(plain_pw: str, stored_hash: str) -> bool:
    for fn_name in ("_verify_password", "verify_password", "_check_password"):
        fn = globals().get(fn_name)
        if callable(fn):
            try:
                return bool(fn(plain_pw, stored_hash))
            except Exception:
                pass
    try:
        import bcrypt
        return bcrypt.checkpw(plain_pw.encode("utf-8"), stored_hash.encode("utf-8"))
    except Exception:
        return False


def _make_new_pw_hash(plain_pw: str) -> str:
    for fn_name in ("_hash_password", "hash_password"):
        fn = globals().get(fn_name)
        if callable(fn):
            return str(fn(plain_pw))
    import bcrypt
    return bcrypt.hashpw(plain_pw.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


@router.patch("/me/profile")
def update_my_profile(body: MyProfileUpdateRequest, user: dict = Depends(current_user)):
    from db import ensure_branding_and_avatar_schema
    ensure_branding_and_avatar_schema()
    updates = {}

    if body.avatar_url is not None:
        updates["avatar_url"] = body.avatar_url.strip()[:500]

    if body.new_password and body.new_password.strip():
        new_pw = body.new_password.strip()
        cur_pw = (body.current_password or "").strip()
        if not cur_pw:
            raise HTTPException(status_code=422, detail="กรุณากรอกรหัสผ่านปัจจุบันเพื่อยืนยันตัวตนก่อนเปลี่ยนรหัสผ่านใหม่")
        if len(new_pw) < 6:
            raise HTTPException(status_code=422, detail="รหัสผ่านใหม่ต้องมีความยาวอย่างน้อย 6 ตัวอักษร")
        with db() as c:
            u_row = c.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()
        if not u_row or not _check_old_pw(cur_pw, u_row["password_hash"]):
            raise HTTPException(status_code=403, detail="รหัสผ่านปัจจุบันไม่ถูกต้อง")
        updates["password_hash"] = _make_new_pw_hash(new_pw)

    if updates:
        cols = ", ".join(f"{k} = ?" for k in updates)
        with db() as c:
            c.execute(f"UPDATE users SET {cols} WHERE id = ?", (*updates.values(), user["id"]))
    return get_my_profile(user)
