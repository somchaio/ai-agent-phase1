"""smart_api_chat.py - โมดูลสำหรับรอบที่ 4:
1) Low-Code Smart API Connector: แปลงคำสั่ง cURL อัตโนมัติ, ทดสอบและแนะนำ JSON Root Path / Fields,
   เก็บคำอธิบายเครื่องมือ + Parameter Hints ให้ AI เรียกแม่นยำ พร้อม In-Memory TTL Cache (180s) และเกราะ SSRF/PDPA
2) Chat Pinning & Folders: ปักหมุดห้องแชทสำคัญไว้บนสุดและจัดกลุ่มโฟลเดอร์แชทใน Sidebar"""
from __future__ import annotations

import json
import logging
import re
import shlex
import sqlite3
import threading
import time
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import requests
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agents.tools import _check_public_url, _is_pii_column_name, _mask_pii_in_text_patterns, _mask_single_pii_value
from db import db, get_api_connection
from web import CHAT_ID_PATTERN, current_user, require_admin

log = logging.getLogger("agent-api")

smart_router = APIRouter(prefix="/web", tags=["smart-api-and-chats"])

# ---------- In-Memory Short TTL Cache สำหรับ Smart Data API ----------
_API_CACHE_LOCK = threading.Lock()
_API_TTL_CACHE: dict[str, tuple[float, Any]] = {}
DEFAULT_CACHE_TTL = 180  # 3 นาที


def clear_smart_api_cache() -> None:
    with _API_CACHE_LOCK:
        _API_TTL_CACHE.clear()


def get_cached_api_response(cache_key: str) -> Any | None:
    now = time.monotonic()
    with _API_CACHE_LOCK:
        entry = _API_TTL_CACHE.get(cache_key)
        if not entry:
            return None
        exp, val = entry
        if now >= exp:
            _API_TTL_CACHE.pop(cache_key, None)
            return None
        return val


def set_cached_api_response(cache_key: str, value: Any, ttl_seconds: int = DEFAULT_CACHE_TTL) -> None:
    if ttl_seconds <= 0:
        return
    now = time.monotonic()
    with _API_CACHE_LOCK:
        if len(_API_TTL_CACHE) > 256:
            expired = [k for k, (exp, _) in _API_TTL_CACHE.items() if now >= exp]
            for k in expired:
                _API_TTL_CACHE.pop(k, None)
            if len(_API_TTL_CACHE) > 256:
                _API_TTL_CACHE.clear()
        _API_TTL_CACHE[cache_key] = (now + ttl_seconds, value)


# ---------------------------------------------------------------
# 1. Schema Migration สำหรับ Smart API Configs & Chat Pinning/Folders
# ---------------------------------------------------------------
SMART_API_SCHEMA = """
CREATE TABLE IF NOT EXISTS smart_api_configs (
    conn_id          TEXT PRIMARY KEY,
    http_method      TEXT NOT NULL DEFAULT 'GET',
    json_root_path   TEXT NOT NULL DEFAULT '',
    selected_fields  TEXT NOT NULL DEFAULT '[]',
    tool_description TEXT NOT NULL DEFAULT '',
    param_hints      TEXT NOT NULL DEFAULT '',
    extra_headers    TEXT NOT NULL DEFAULT '{}',
    default_params   TEXT NOT NULL DEFAULT '{}',
    cache_ttl_sec    INTEGER NOT NULL DEFAULT 180,
    updated_at       REAL NOT NULL
);
"""


def ensure_round4_schema(conn: sqlite3.Connection | None = None) -> None:
    def _apply(c: sqlite3.Connection) -> None:
        c.execute(SMART_API_SCHEMA.strip())
        chat_cols = {r[1] for r in c.execute("PRAGMA table_info(chats)").fetchall()}
        if chat_cols:
            if "is_pinned" not in chat_cols:
                c.execute("ALTER TABLE chats ADD COLUMN is_pinned INTEGER NOT NULL DEFAULT 0")
            if "folder_name" not in chat_cols:
                c.execute("ALTER TABLE chats ADD COLUMN folder_name TEXT NOT NULL DEFAULT ''")

    if conn is not None:
        _apply(conn)
    else:
        with db() as c:
            _apply(c)


# ---------------------------------------------------------------
# 2. One-Click cURL Parser & JSON Root Path / Field Extractor
# ---------------------------------------------------------------
_AUTH_HEADER_CANDIDATES = {
    "authorization", "api-key", "x-api-key", "apikey", "token", "x-auth-token", "access-token",
}
_SKIP_CURL_HEADERS = {"user-agent", "accept-encoding", "connection", "host", "content-length"}


def parse_curl_command(curl_text: str) -> dict[str, Any]:
    """แปลงคำสั่ง cURL เป็นโครงสร้างตั้งค่า API (Method, Base URL, Query Params, Auth Header/Key, Extra Headers)"""
    cleaned = (curl_text or "").strip()
    if not cleaned:
        raise ValueError("กรุณาวางคำสั่ง cURL")

    # รวมบรรทัดที่ต่อด้วย backslash (\) หรือ caret (^) ของ Windows CMD
    cleaned = re.sub(r"\\\r?\n\s*", " ", cleaned)
    cleaned = re.sub(r"\^\r?\n\s*", " ", cleaned)

    try:
        tokens = shlex.split(cleaned)
    except ValueError as e:
        raise ValueError(f"รูปแบบเครื่องหมายคำพูดในคำสั่ง cURL ไม่สมบูรณ์: {e}") from e

    if not tokens:
        raise ValueError("ไม่พบข้อมูลในคำสั่ง cURL")
    if tokens[0].lower() in ("curl", "curl.exe"):
        tokens = tokens[1:]

    method = ""
    raw_url = ""
    headers: dict[str, str] = {}
    body_data = ""

    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in ("-X", "--request") and i + 1 < len(tokens):
            method = tokens[i + 1].upper().strip()
            i += 2
            continue
        if tok.startswith("-X") and len(tok) > 2:
            method = tok[2:].upper().strip()
            i += 1
            continue
        if tok in ("-H", "--header") and i + 1 < len(tokens):
            hdr_line = tokens[i + 1]
            if ":" in hdr_line:
                hk, hv = hdr_line.split(":", 1)
                hk_clean = hk.strip()
                if hk_clean.lower() not in _SKIP_CURL_HEADERS:
                    headers[hk_clean] = hv.strip()
            i += 2
            continue
        if tok in ("-u", "--user") and i + 1 < len(tokens):
            import base64
            b64 = base64.b64encode(tokens[i + 1].encode("utf-8")).decode("ascii")
            headers["Authorization"] = f"Basic {b64}"
            i += 2
            continue
        if tok in ("-d", "--data", "--data-raw", "--data-binary") and i + 1 < len(tokens):
            body_data = tokens[i + 1]
            if not method:
                method = "POST"
            i += 2
            continue
        if tok in ("--url",) and i + 1 < len(tokens):
            raw_url = tokens[i + 1].strip()
            i += 2
            continue
        if not tok.startswith("-") and tok.startswith(("http://", "https://")) and not raw_url:
            raw_url = tok.strip()
            i += 1
            continue
        i += 1

    if not raw_url:
        raise ValueError("ไม่พบ URL (http:// หรือ https://) ในคำสั่ง cURL")

    parsed_u = urlparse(raw_url)
    query_pairs = dict(parse_qsl(parsed_u.query, keep_blank_values=True))
    resource_id = str(query_pairs.pop("resource_id", "") or "").strip()

    clean_base_url = urlunparse((parsed_u.scheme, parsed_u.netloc, parsed_u.path, "", "", ""))

    auth_header = ""
    api_key = ""
    extra_headers: dict[str, str] = {}

    for hk, hv in headers.items():
        if not auth_header and hk.lower() in _AUTH_HEADER_CANDIDATES:
            auth_header = hk
            if hk.lower() == "authorization" and hv.lower().startswith("bearer "):
                api_key = hv[7:].strip()
            else:
                api_key = hv
        else:
            extra_headers[hk] = hv

    # กรณีส่ง api_key มาใน Query String เช่น ?api_key=xxx หรือ ?token=xxx
    if not api_key:
        for qk in list(query_pairs.keys()):
            if qk.lower() in ("api_key", "apikey", "key", "token", "access_token"):
                # เก็บไว้ใน default_params เพื่อให้ยิงเหมือนต้นฉบับ หรือแจ้งให้ผู้ใช้เห็น
                pass

    use_method = method if method in ("GET", "POST") else "GET"
    body_params: dict[str, Any] = {}
    if body_data and use_method == "POST":
        try:
            parsed_body = json.loads(body_data)
            if isinstance(parsed_body, dict):
                body_params = parsed_body
        except json.JSONDecodeError:
            pass

    merged_params = {**query_pairs, **body_params}
    return {
        "method": use_method,
        "url": clean_base_url,
        "auth_header": auth_header or "Authorization",
        "api_key": api_key,
        "resource_id": resource_id,
        "extra_headers": extra_headers,
        "default_params": merged_params,
        "suggested_param_hints": ", ".join(merged_params.keys()),
    }


def extract_by_json_path(data: Any, dot_path: str) -> Any:
    """ดึงข้อมูลย่อยตาม JSON Dot Path เช่น 'result.records' หรือ 'data.items.0'"""
    clean = (dot_path or "").strip().strip(".")
    if not clean:
        return data
    cur = data
    for part in clean.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit():
            idx = int(part)
            if 0 <= idx < len(cur):
                cur = cur[idx]
            else:
                return None
        else:
            return None
    return cur


def discover_json_array_paths(data: Any, prefix: str = "", depth: int = 0) -> list[dict[str, Any]]:
    """สำรวจหาตำแหน่งที่มีรายการข้อมูล (list of dicts) ใน JSON เพื่อแนะนำ JSON Root Path อัตโนมัติ"""
    candidates: list[dict[str, Any]] = []
    if depth > 4:
        return candidates
    if isinstance(data, list):
        dict_items = [x for x in data[:10] if isinstance(x, dict)]
        fields: list[str] = []
        for item in dict_items[:5]:
            for k in item.keys():
                if str(k) not in fields and str(k) != "_id":
                    fields.append(str(k))
        candidates.append({
            "path": prefix,
            "count": len(data),
            "fields": fields[:60],
        })
        return candidates

    if isinstance(data, dict):
        for k, v in data.items():
            sub_path = f"{prefix}.{k}" if prefix else str(k)
            candidates.extend(discover_json_array_paths(v, sub_path, depth + 1))
    return candidates


def apply_smart_json_mapping(
    data: Any,
    *,
    json_root_path: str = "",
    selected_fields: list[str] | None = None,
    max_rows: int = 25,
    max_chars: int = 7000,
    mask_pii: bool = False,
) -> str:
    """ตัดเฉพาะ Root Path และฟิลด์ที่แอดมินเลือก (ประหยัด Token 70-80%) พร้อมพราง PII สำหรับ User ทั่วไป"""
    target = extract_by_json_path(data, json_root_path) if json_root_path.strip() else data
    if target is None:
        target = data

    keep_fields = [f.strip() for f in (selected_fields or []) if f and f.strip()]

    def _clean_record(rec: Any) -> Any:
        if not isinstance(rec, dict):
            return _mask_pii_in_text_patterns(str(rec)) if mask_pii and isinstance(rec, str) else rec
        keys_iter = [k for k in keep_fields if k in rec] if keep_fields else [k for k in rec.keys() if k != "_id"]
        out_rec: dict[str, Any] = {}
        for k in keys_iter:
            val = rec.get(k)
            if mask_pii and val is not None:
                sval = str(val)
                if _is_pii_column_name(str(k)):
                    val = _mask_single_pii_value(sval, str(k))
                elif isinstance(val, str):
                    val = _mask_pii_in_text_patterns(sval)
            out_rec[k] = val
        return out_rec

    if isinstance(target, list):
        sliced = [_clean_record(r) for r in target[:max_rows]]
        payload = {"total_in_page": len(target), "returned_rows": len(sliced), "records": sliced}
        txt = json.dumps(payload, ensure_ascii=False, indent=2)
        return txt[:max_chars] + ("\n... (ตัดข้อความบางส่วน)" if len(txt) > max_chars else "")

    if isinstance(target, dict):
        # หากไม่ได้ระบุ json_root_path แต่โครงสร้างเป็น CKAN / REST มาตรฐาน ให้ตรวจหา list อัตโนมัติ
        if not json_root_path.strip():
            cands = discover_json_array_paths(target)
            if cands and cands[0]["path"]:
                sub_list = extract_by_json_path(target, cands[0]["path"])
                if isinstance(sub_list, list):
                    sliced = [_clean_record(r) for r in sub_list[:max_rows]]
                    payload = {
                        "matched_path": cands[0]["path"],
                        "returned_rows": len(sliced),
                        "records": sliced,
                    }
                    txt = json.dumps(payload, ensure_ascii=False, indent=2)
                    return txt[:max_chars] + ("\n... (ตัดข้อความบางส่วน)" if len(txt) > max_chars else "")
        cleaned_dict = _clean_record(target)
        txt = json.dumps(cleaned_dict, ensure_ascii=False, indent=2)
        return txt[:max_chars]

    txt = str(target)
    return (_mask_pii_in_text_patterns(txt) if mask_pii else txt)[:max_chars]


# ---------------------------------------------------------------
# 3. อ่าน/บันทึก Smart API Config คู่กับตาราง api_connections
# ---------------------------------------------------------------
def get_smart_api_config(conn_id: str) -> dict[str, Any]:
    ensure_round4_schema()
    cid = (conn_id or "").strip().lower()
    default_cfg = {
        "conn_id": cid,
        "http_method": "GET",
        "json_root_path": "",
        "selected_fields": [],
        "tool_description": "",
        "param_hints": "",
        "extra_headers": {},
        "default_params": {},
        "cache_ttl_sec": DEFAULT_CACHE_TTL,
    }
    if not cid:
        return default_cfg
    with db() as c:
        row = c.execute("SELECT * FROM smart_api_configs WHERE LOWER(conn_id) = ? LIMIT 1", (cid,)).fetchone()
    if not row:
        return default_cfg
    try:
        sel_f = json.loads(row["selected_fields"] or "[]")
    except json.JSONDecodeError:
        sel_f = []
    try:
        ext_h = json.loads(row["extra_headers"] or "{}")
    except json.JSONDecodeError:
        ext_h = {}
    try:
        def_p = json.loads(row["default_params"] or "{}")
    except json.JSONDecodeError:
        def_p = {}
    return {
        "conn_id": row["conn_id"],
        "http_method": (row["http_method"] or "GET").upper(),
        "json_root_path": row["json_root_path"] or "",
        "selected_fields": sel_f if isinstance(sel_f, list) else [],
        "tool_description": row["tool_description"] or "",
        "param_hints": row["param_hints"] or "",
        "extra_headers": ext_h if isinstance(ext_h, dict) else {},
        "default_params": def_p if isinstance(def_p, dict) else {},
        "cache_ttl_sec": int(row["cache_ttl_sec"] if row["cache_ttl_sec"] is not None else DEFAULT_CACHE_TTL),
    }


def list_all_smart_api_configs() -> dict[str, dict[str, Any]]:
    ensure_round4_schema()
    with db() as c:
        rows = c.execute("SELECT conn_id FROM smart_api_configs").fetchall()
    return {r["conn_id"].lower(): get_smart_api_config(r["conn_id"]) for r in rows}


def save_smart_api_config(conn_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    ensure_round4_schema()
    cid = (conn_id or "").strip().lower()
    if not cid:
        raise ValueError("ต้องระบุ conn_id")
    method = str(payload.get("http_method") or "GET").upper()
    if method not in ("GET", "POST"):
        method = "GET"
    sel_fields = [str(f).strip() for f in (payload.get("selected_fields") or []) if str(f).strip()]
    extra_hdrs = payload.get("extra_headers") if isinstance(payload.get("extra_headers"), dict) else {}
    def_params = payload.get("default_params") if isinstance(payload.get("default_params"), dict) else {}
    ttl = max(0, min(3600, int(payload.get("cache_ttl_sec", DEFAULT_CACHE_TTL))))

    with db() as c:
        c.execute(
            """INSERT INTO smart_api_configs
               (conn_id, http_method, json_root_path, selected_fields, tool_description,
                param_hints, extra_headers, default_params, cache_ttl_sec, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(conn_id) DO UPDATE SET
                 http_method = excluded.http_method,
                 json_root_path = excluded.json_root_path,
                 selected_fields = excluded.selected_fields,
                 tool_description = excluded.tool_description,
                 param_hints = excluded.param_hints,
                 extra_headers = excluded.extra_headers,
                 default_params = excluded.default_params,
                 cache_ttl_sec = excluded.cache_ttl_sec,
                 updated_at = excluded.updated_at""",
            (
                cid,
                method,
                str(payload.get("json_root_path") or "").strip(),
                json.dumps(sel_fields, ensure_ascii=False),
                str(payload.get("tool_description") or "").strip()[:500],
                str(payload.get("param_hints") or "").strip()[:400],
                json.dumps(extra_hdrs, ensure_ascii=False),
                json.dumps(def_params, ensure_ascii=False),
                ttl,
                time.time(),
            ),
        )
    clear_smart_api_cache()
    return get_smart_api_config(cid)


# ---------------------------------------------------------------
# 4. FastAPI Endpoints: Smart API Helper & Chat Pinning/Folders
# ---------------------------------------------------------------
class CurlParseRequest(BaseModel):
    curl_command: str = Field(min_length=5, max_length=10000)


class SmartApiPreviewRequest(BaseModel):
    conn_id: str = ""
    url: str = Field(min_length=4, max_length=600)
    http_method: str = Field(default="GET", pattern="^(GET|POST)$")
    api_key: str = ""
    auth_header: str = "api-key"
    resource_id: str = ""
    extra_headers: dict[str, str] = Field(default_factory=dict)
    default_params: dict[str, Any] = Field(default_factory=dict)


class SmartApiConfigSaveRequest(BaseModel):
    http_method: str = Field(default="GET", pattern="^(GET|POST)$")
    json_root_path: str = Field(default="", max_length=200)
    selected_fields: list[str] = Field(default_factory=list, max_length=100)
    tool_description: str = Field(default="", max_length=500)
    param_hints: str = Field(default="", max_length=400)
    extra_headers: dict[str, str] = Field(default_factory=dict)
    default_params: dict[str, Any] = Field(default_factory=dict)
    cache_ttl_sec: int = Field(default=180, ge=0, le=3600)


class ChatOrganizeRequest(BaseModel):
    is_pinned: bool | None = None
    folder_name: str | None = Field(default=None, max_length=60)


@smart_router.post("/smart-api/parse-curl")
def api_parse_curl(body: CurlParseRequest, user: dict = Depends(current_user)) -> dict:
    require_admin(user)
    try:
        return parse_curl_command(body.curl_command)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@smart_router.get("/smart-api/configs")
def api_get_all_smart_configs(user: dict = Depends(current_user)) -> dict:
    require_admin(user)
    return {"configs": list_all_smart_api_configs()}


@smart_router.put("/smart-api/configs/{conn_id}")
def api_save_smart_config(
    conn_id: str,
    body: SmartApiConfigSaveRequest,
    user: dict = Depends(current_user),
) -> dict:
    require_admin(user)
    saved = save_smart_api_config(conn_id, body.model_dump())
    return {"ok": True, "config": saved}


@smart_router.post("/smart-api/preview")
def api_preview_and_suggest_json_mapper(
    body: SmartApiPreviewRequest,
    user: dict = Depends(current_user),
) -> dict:
    """ยิงทดสอบ REST/CKAN API สด พร้อมสกัดรายการ JSON Root Paths และรายชื่อฟิลด์ให้แอดมินติ๊กเลือก"""
    require_admin(user)
    target_url = body.url.strip()
    try:
        _check_public_url(target_url)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    use_key = body.api_key.strip()
    if (not use_key or "•" in use_key) and body.conn_id:
        existing = get_api_connection(body.conn_id, include_secret=True)
        if existing and existing.get("api_key"):
            use_key = str(existing["api_key"])

    headers = {"Accept": "application/json", "User-Agent": "AI-Agent-DataConnector/1.0"}
    for hk, hv in (body.extra_headers or {}).items():
        if hk and hv and hk.lower() not in _SKIP_CURL_HEADERS:
            headers[hk.strip()] = str(hv).strip()
    if use_key:
        hdr = (body.auth_header or "api-key").strip()
        if hdr.lower() == "authorization" and not use_key.lower().startswith(("bearer ", "basic ")):
            headers["Authorization"] = f"Bearer {use_key}"
        else:
            headers[hdr] = use_key

    params = dict(body.default_params or {})
    if body.resource_id.strip():
        params.setdefault("resource_id", body.resource_id.strip())
    if "datastore_search" in target_url.lower():
        params.setdefault("limit", 5)

    t0 = time.perf_counter()
    try:
        if body.http_method.upper() == "POST":
            resp = requests.post(target_url, headers=headers, json=params or {}, timeout=15)
        else:
            resp = requests.get(target_url, headers=headers, params=params or None, timeout=15)
        ms = max(1, int((time.perf_counter() - t0) * 1000))
        if resp.status_code >= 400:
            raise HTTPException(status_code=502, detail=f"API ตอบกลับ HTTP {resp.status_code}: {resp.text[:200]}")
        data = resp.json()
    except HTTPException:
        raise
    except ValueError:
        raise HTTPException(status_code=502, detail="ผลลัพธ์จาก API ไม่ใช่รูปแบบ JSON")
    except requests.RequestException as e:
        raise HTTPException(status_code=502, detail=f"เชื่อมต่อ API ไม่สำเร็จ: {e}")

    array_paths = discover_json_array_paths(data)
    top_fields: list[str] = []
    if array_paths:
        top_fields = array_paths[0]["fields"]
    elif isinstance(data, dict):
        top_fields = [str(k) for k in list(data.keys())[:50]]

    sample_str = json.dumps(data, ensure_ascii=False, indent=2)[:2500]
    return {
        "ok": True,
        "ms": ms,
        "suggested_paths": array_paths[:8],
        "top_fields": top_fields,
        "sample_json": sample_str,
    }


# ---------- Chat Pinning & Folders Endpoints ----------
@smart_router.patch("/chats/{chat_id}/organize")
def api_organize_chat(
    chat_id: str,
    body: ChatOrganizeRequest,
    user: dict = Depends(current_user),
) -> dict:
    """ปักหมุด/เลิกปักหมุดห้องแชท หรือย้ายเข้าโฟลเดอร์หมวดหมู่ของผู้ใช้คนนั้น"""
    if not re.fullmatch(CHAT_ID_PATTERN, chat_id):
        raise HTTPException(status_code=404, detail="ไม่พบแชทนี้")
    ensure_round4_schema()
    with db() as c:
        row = c.execute(
            "SELECT id, title, is_pinned, folder_name FROM chats WHERE id = ? AND user_id = ?",
            (chat_id, user["id"]),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="ไม่พบแชทนี้")

        new_pin = int(body.is_pinned) if body.is_pinned is not None else int(row["is_pinned"] or 0)
        new_folder = (
            re.sub(r"\s+", " ", body.folder_name).strip()[:60]
            if body.folder_name is not None
            else (row["folder_name"] or "")
        )
        c.execute(
            "UPDATE chats SET is_pinned = ?, folder_name = ? WHERE id = ? AND user_id = ?",
            (new_pin, new_folder, chat_id, user["id"]),
        )
    return {
        "ok": True,
        "id": chat_id,
        "is_pinned": bool(new_pin),
        "folder_name": new_folder,
    }


@smart_router.get("/chat-folders")
def api_list_chat_folders(user: dict = Depends(current_user)) -> dict:
    ensure_round4_schema()
    with db() as c:
        rows = c.execute(
            "SELECT DISTINCT folder_name FROM chats "
            "WHERE user_id = ? AND folder_name != '' ORDER BY folder_name ASC",
            (user["id"],),
        ).fetchall()
    return {"folders": [r["folder_name"] for r in rows]}
