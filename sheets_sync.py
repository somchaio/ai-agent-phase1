"""sheets_sync.py - เชื่อมต่อและซิงก์ข้อมูลจาก Google Sheets เข้าสู่คลังความรู้และ TableStore (tables.sqlite)
รองรับทั้งลิงก์เปิดสิทธิ์อ่านทั่วไป (Public Export CSV/XLSX) และชีตภายในองค์กรผ่าน Google Service Account JSON
รักษามาตรฐาน RBAC 3 ระดับ, ป้องกัน SSRF, และคงชื่อตารางเดิมเพื่อเชื่อมกับ Data Dictionary & PDPA อัตโนมัติ"""
from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from typing import Any
from urllib.parse import parse_qs, quote, urljoin, urlparse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from db import db, delete_doc_from_fts, get_api_connection, upsert_api_connection
from ingest.web_fetch import BlockedBySSRF, validate_url_ssrf
from knowledge import clean_filename
from web import current_user, is_kb_editor_or_admin, require_admin, require_kb_editor_or_admin

log = logging.getLogger("agent-api")

sheets_router = APIRouter(prefix="/web/sheets", tags=["google-sheets"])

GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
GOOGLE_SHEETS_SCOPE = (
    "https://www.googleapis.com/auth/spreadsheets.readonly "
    "https://www.googleapis.com/auth/drive.readonly"
)
SERVICE_ACCOUNT_CONN_ID = "google_sheets_sa"
MAX_SHEET_BYTES = 25 * 1024 * 1024  # 25 MB

_SHEET_ID_RE = re.compile(r"/spreadsheets/d/([a-zA-Z0-9_-]{15,120})")
_GID_RE = re.compile(r"(?:[?#&]gid=)(\d+)")

_auto_sheets_started = False
_auto_sheets_lock = threading.Lock()

SHEETS_SCHEMA = """
CREATE TABLE IF NOT EXISTS google_sheet_sources (
    id                  TEXT PRIMARY KEY,
    doc_id              TEXT NOT NULL,
    owner_id            INTEGER,
    title               TEXT NOT NULL,
    sheet_url           TEXT NOT NULL,
    spreadsheet_id      TEXT NOT NULL,
    gid                 TEXT NOT NULL DEFAULT '',
    sheet_name          TEXT NOT NULL DEFAULT '',
    auth_mode           TEXT NOT NULL DEFAULT 'auto',
    sync_enabled        INTEGER NOT NULL DEFAULT 0,
    sync_interval_hours INTEGER NOT NULL DEFAULT 24,
    last_synced_at      REAL,
    next_sync_at        REAL,
    last_status         TEXT NOT NULL DEFAULT 'pending',
    last_error          TEXT NOT NULL DEFAULT '',
    last_sha256         TEXT NOT NULL DEFAULT '',
    row_count           INTEGER NOT NULL DEFAULT 0,
    created_at          REAL NOT NULL,
    updated_at          REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gsheets_doc ON google_sheet_sources(doc_id);
"""


def ensure_sheets_table(conn: sqlite3.Connection | None = None) -> None:
    if conn is not None:
        conn.executescript(SHEETS_SCHEMA)
        return
    with db() as c:
        c.executescript(SHEETS_SCHEMA)


# ---------------------------------------------------------------
# 1. แยกและตรวจสอบลิงก์ Google Sheets (บังคับเฉพาะ docs.google.com)
# ---------------------------------------------------------------
def parse_google_sheet_url(url: str) -> dict[str, str]:
    clean = (url or "").strip()
    if not clean:
        raise ValueError("กรุณาระบุลิงก์ Google Sheets")
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("ลิงก์ Google Sheets ต้องขึ้นต้นด้วย https://")
    host = (parsed.hostname or "").lower()
    if host != "docs.google.com":
        raise ValueError("อนุญาตเฉพาะลิงก์จาก docs.google.com เท่านั้น")

    m_id = _SHEET_ID_RE.search(parsed.path or "")
    if not m_id:
        raise ValueError("ไม่พบรหัสเอกสาร (Spreadsheet ID) ในลิงก์ Google Sheets ที่ระบุ")
    spreadsheet_id = m_id.group(1)

    gid = ""
    qs = parse_qs(parsed.query)
    if "gid" in qs and qs["gid"]:
        gid = str(qs["gid"][0]).strip()
    else:
        m_gid = _GID_RE.search(clean)
        if m_gid:
            gid = m_gid.group(1)

    if gid and not gid.isdigit():
        raise ValueError("รหัสแท็บชีต (gid) ต้องเป็นตัวเลขเท่านั้น")

    canonical = f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit"
    if gid:
        canonical += f"#gid={gid}"
    return {
        "spreadsheet_id": spreadsheet_id,
        "gid": gid,
        "canonical_url": canonical,
    }


# ---------------------------------------------------------------
# 2. จัดการ Google Service Account JSON (สำหรับชีตส่วนตัวภายในองค์กร)
# ---------------------------------------------------------------
def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def parse_service_account_json(raw_json: str) -> dict[str, str]:
    try:
        info = json.loads((raw_json or "").strip())
    except json.JSONDecodeError as e:
        raise ValueError(f"รูปแบบ JSON ของ Service Account ไม่ถูกต้อง: {e}") from e
    if not isinstance(info, dict):
        raise ValueError("ข้อมูล Service Account ต้องเป็น JSON Object")
    client_email = str(info.get("client_email") or "").strip()
    private_key = str(info.get("private_key") or "").strip()
    token_uri = str(info.get("token_uri") or GOOGLE_TOKEN_URI).strip()
    if not client_email or "@" not in client_email:
        raise ValueError("ไม่พบ client_email ในไฟล์ Service Account JSON")
    if "BEGIN PRIVATE KEY" not in private_key:
        raise ValueError("ไม่พบ private_key ที่ถูกต้องในไฟล์ Service Account JSON")
    if not token_uri.startswith("https://"):
        token_uri = GOOGLE_TOKEN_URI
    return {
        "client_email": client_email,
        "private_key": private_key,
        "project_id": str(info.get("project_id") or "").strip(),
        "token_uri": token_uri,
    }


def get_service_account_status() -> dict[str, Any]:
    conn_info = get_api_connection(SERVICE_ACCOUNT_CONN_ID, include_secret=True)
    if not conn_info or not conn_info.get("api_key"):
        return {"configured": False, "client_email": "", "project_id": ""}
    try:
        sa = parse_service_account_json(conn_info["api_key"])
        return {
            "configured": True,
            "client_email": sa["client_email"],
            "project_id": sa["project_id"],
        }
    except ValueError:
        return {"configured": False, "client_email": "", "project_id": ""}


def get_service_account_access_token(
    sa_info: dict[str, str] | None = None,
    client: httpx.Client | None = None,
    resolver=None,
) -> str:
    """สร้าง RS256 JWT และแลก OAuth2 Access Token แบบ Read-Only สำหรับ Google Sheets/Drive API"""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    if sa_info is None:
        conn_info = get_api_connection(SERVICE_ACCOUNT_CONN_ID, include_secret=True)
        if not conn_info or not conn_info.get("api_key"):
            raise ValueError("ยังไม่ได้ตั้งค่า Google Service Account JSON ในระบบ")
        sa_info = parse_service_account_json(conn_info["api_key"])

    now = int(time.time())
    token_uri = sa_info.get("token_uri") or GOOGLE_TOKEN_URI
    validate_url_ssrf(token_uri, resolver=resolver)

    header_b64 = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode("utf-8"))
    payload_b64 = _b64url(
        json.dumps(
            {
                "iss": sa_info["client_email"],
                "scope": GOOGLE_SHEETS_SCOPE,
                "aud": token_uri,
                "iat": now,
                "exp": now + 3600,
            }
        ).encode("utf-8")
    )
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    priv_key = serialization.load_pem_private_key(sa_info["private_key"].encode("utf-8"), password=None)
    signature = priv_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    assertion = f"{header_b64}.{payload_b64}.{_b64url(signature)}"

    own_client = client is None
    if own_client:
        client = httpx.Client(timeout=15.0, follow_redirects=False)
    try:
        resp = client.post(
            token_uri,
            data={
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": assertion,
            },
        )
        if resp.status_code >= 400:
            raise ValueError(f"ขอ Access Token จาก Google ไม่สำเร็จ (HTTP {resp.status_code})")
        data = resp.json()
        tok = str(data.get("access_token") or "").strip()
        if not tok:
            raise ValueError("ไม่ได้รับ access_token จาก Google OAuth2")
        return tok
    finally:
        if own_client:
            client.close()


# ---------------------------------------------------------------
# 3. ดึงข้อมูลตารางจาก Google Sheets (Public URL หรือ Service Account API)
# ---------------------------------------------------------------
def _safe_get_bytes(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    client: httpx.Client | None = None,
    resolver=None,
) -> tuple[bytes, str]:
    """ดาวน์โหลดไฟล์จาก Google พร้อมตรวจ SSRF ทุกจังหวะ Redirect (สูงสุด 5 ครั้ง)"""
    own_client = client is None
    if own_client:
        client = httpx.Client(timeout=25.0, follow_redirects=False)
    cur_url = url
    try:
        for _ in range(6):
            validate_url_ssrf(cur_url, resolver=resolver)
            resp = client.get(cur_url, headers=headers or {}, follow_redirects=False)
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get("location")
                if not loc:
                    raise ValueError("Google ส่ง Redirect โดยไม่มีปลายทาง")
                cur_url = urljoin(cur_url, loc)
                continue
            if resp.status_code in (401, 403):
                raise PermissionError(
                    "ไม่มีสิทธิ์เข้าถึงชีตนี้ กรุณาเปิดสิทธิ์ 'ทุกคนที่มีลิงก์อ่านได้' หรือแชร์ชีตให้อีเมล Service Account"
                )
            if resp.status_code == 404:
                raise ValueError("ไม่พบเอกสาร Google Sheets นี้ (ตรวจสอบลิงก์หรือรหัสเอกสารอีกครั้ง)")
            if resp.status_code >= 400:
                raise ValueError(f"ดึงข้อมูลจาก Google Sheets ไม่สำเร็จ (HTTP {resp.status_code})")
            if len(resp.content) > MAX_SHEET_BYTES:
                raise ValueError("ข้อมูลใน Google Sheets มีขนาดใหญ่เกิน 25 MB")
            ctype = (resp.headers.get("content-type") or "").lower()
            if "text/html" in ctype and b"<html" in resp.content[:512].lower():
                raise PermissionError(
                    "ชีตนี้ยังไม่ได้เปิดสิทธิ์สาธารณะ (ระบบถูกส่งไปหน้าล็อกอิน Google) กรุณาแชร์ชีตให้ Service Account หรือตั้งเป็น Anyone with link"
                )
            return resp.content, ctype
        raise ValueError("Redirect เกินจำนวนครั้งที่กำหนด")
    finally:
        if own_client:
            client.close()


def parse_sheet_names(raw_sheet_name: str) -> list[str]:
    """แปลงค่าคอลัมน์ sheet_name (รองรับทั้งชื่อเดี่ยวเดิม และ JSON array สำหรับหลายแท็บ)"""
    txt = (raw_sheet_name or "").strip()
    if not txt:
        return []
    if txt.startswith("["):
        try:
            arr = json.loads(txt)
            if isinstance(arr, list):
                return [str(x).strip() for x in arr if str(x).strip()]
        except json.JSONDecodeError:
            pass
    return [txt]


def encode_sheet_names(names: list[str]) -> str:
    """บีบอัดรายชื่อแท็บลงฟิลด์ sheet_name โดยรักษาความเข้ากันได้กับรูปแบบชื่อเดี่ยวเดิม"""
    cleaned: list[str] = []
    for n in names:
        s = str(n or "").strip()
        if s and s not in cleaned:
            cleaned.append(s)
    if not cleaned:
        return ""
    if len(cleaned) == 1 and not cleaned[0].startswith("["):
        return cleaned[0]
    return json.dumps(cleaned, ensure_ascii=False)


def _filter_xlsx_sheets(raw_xlsx: bytes, wanted_sheets: list[str]) -> bytes:
    """ตัดเฉพาะแท็บชีตที่ผู้ใช้ติ๊กเลือกออกจากไฟล์ .xlsx"""
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(raw_xlsx), data_only=True)
    try:
        wanted_set = set(wanted_sheets)
        for ws_title in list(wb.sheetnames):
            if ws_title not in wanted_set:
                wb.remove(wb[ws_title])
        if not wb.sheetnames:
            raise ValueError(f"ไม่พบแท็บชีตที่เลือก ({', '.join(wanted_sheets)}) ในเอกสารนี้")
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()
    finally:
        wb.close()


def _build_xlsx_from_sheet_rows(tabs_data: list[tuple[str, list[list[Any]]]]) -> bytes:
    """สร้างไฟล์ .xlsx เฉพาะแท็บที่เลือก (ใช้เป็น Fallback กรณีดึงผ่าน Sheets Values batchGet)"""
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    used: set[str] = set()
    for raw_title, rows in tabs_data:
        safe_t = re.sub(r"[:\\/?*\[\]]", "_", (raw_title or "Sheet")).strip()[:31] or "Sheet"
        base_t, seq = safe_t, 2
        while safe_t in used:
            suf = f"_{seq}"
            safe_t = f"{base_t[:31 - len(suf)]}{suf}"
            seq += 1
        used.add(safe_t)
        ws = wb.create_sheet(title=safe_t)
        for r in rows:
            ws.append(list(r))
    out = io.BytesIO()
    wb.save(out)
    wb.close()
    return out.getvalue()

def fetch_sheet_payload(
    spreadsheet_id: str,
    *,
    gid: str = "",
    sheet_name: str = "",
    auth_mode: str = "auto",
    client: httpx.Client | None = None,
    resolver=None,
) -> tuple[bytes, str]:
    """คืนค่า (raw_bytes, ext) รองรับทั้ง 1 แท็บ (.csv), บางแท็บที่ติ๊กเลือก (.xlsx) และทุกแท็บ (.xlsx)"""
    mode = (auth_mode or "auto").strip().lower()
    sa_status = get_service_account_status()
    selected_sheets = parse_sheet_names(sheet_name)
    clean_sheet_name = selected_sheets[0] if len(selected_sheets) == 1 else ""
    clean_gid = (gid or "").strip() if not selected_sheets else ""

    def _fetch_via_service_account() -> tuple[bytes, str]:
        token = get_service_account_access_token(client=client, resolver=resolver)
        auth_hdr = {"Authorization": f"Bearer {token}"}

        # กรณีติ๊กเลือกหลายแท็บ (ตั้งแต่ 2 แท็บขึ้นไป แต่ไม่เอาทั้งหมด)
        if len(selected_sheets) >= 2:
            export_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            drv_url = f"https://www.googleapis.com/drive/v3/files/{spreadsheet_id}/export?mimeType={quote(export_mime)}"
            try:
                raw_xlsx, _ = _safe_get_bytes(drv_url, headers=auth_hdr, client=client, resolver=resolver)
                return _filter_xlsx_sheets(raw_xlsx, selected_sheets), ".xlsx"
            except ValueError:
                # Fallback กรณีไฟล์รวมใหญ่เกินเพดาน Drive Export ให้ดึงเฉพาะแท็บที่เลือกผ่าน batchGet
                q_ranges = "&".join(f"ranges={quote(t, safe='')}" for t in selected_sheets)
                batch_url = f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}/values:batchGet?{q_ranges}"
                raw_b, _ = _safe_get_bytes(batch_url, headers=auth_hdr, client=client, resolver=resolver)
                b_obj = json.loads(raw_b.decode("utf-8"))
                v_ranges = b_obj.get("valueRanges") or []
                tabs_data = [
                    (selected_sheets[i], vr.get("values") or [])
                    for i, vr in enumerate(v_ranges)
                    if i < len(selected_sheets) and (vr.get("values") or [])
                ]
                if not tabs_data:
                    raise ValueError("ไม่พบข้อมูลในแท็บชีตที่เลือก")
                return _build_xlsx_from_sheet_rows(tabs_data), ".xlsx"

        if clean_sheet_name or clean_gid:
            target_title = clean_sheet_name
            if not target_title and clean_gid:
                meta_url = f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}?fields=sheets.properties"
                raw_meta, _ = _safe_get_bytes(meta_url, headers=auth_hdr, client=client, resolver=resolver)
                meta_obj = json.loads(raw_meta.decode("utf-8"))
                for sh in meta_obj.get("sheets") or []:
                    props = sh.get("properties") or {}
                    if str(props.get("sheetId", "")) == clean_gid:
                        target_title = str(props.get("title") or "")
                        break
                if not target_title:
                    raise ValueError(f"ไม่พบแท็บชีตที่มี gid={clean_gid}")

            enc_range = quote(target_title, safe="")
            val_url = f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}/values/{enc_range}"
            raw_vals, _ = _safe_get_bytes(val_url, headers=auth_hdr, client=client, resolver=resolver)
            val_obj = json.loads(raw_vals.decode("utf-8"))
            rows = val_obj.get("values") or []
            if not rows:
                raise ValueError("ไม่พบข้อมูลในแท็บชีตที่เลือก")
            buf = io.StringIO()
            writer = csv.writer(buf)
            for r in rows:
                writer.writerow(r)
            return buf.getvalue().encode("utf-8-sig"), ".csv"

        export_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        drv_url = f"https://www.googleapis.com/drive/v3/files/{spreadsheet_id}/export?mimeType={quote(export_mime)}"
        raw_xlsx, _ = _safe_get_bytes(drv_url, headers=auth_hdr, client=client, resolver=resolver)
        return raw_xlsx, ".xlsx"

    def _fetch_via_public_link() -> tuple[bytes, str]:
        if len(selected_sheets) >= 2:
            pub_url = f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/export?format=xlsx"
            raw_b, _ = _safe_get_bytes(pub_url, client=client, resolver=resolver)
            return _filter_xlsx_sheets(raw_b, selected_sheets), ".xlsx"
        if clean_sheet_name:
            pub_url = (
                f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/gviz/tq"
                f"?tqx=out:csv&sheet={quote(clean_sheet_name)}"
            )
            raw_b, _ = _safe_get_bytes(pub_url, client=client, resolver=resolver)
            return raw_b, ".csv"
        if clean_gid:
            pub_url = f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/export?format=csv&gid={clean_gid}"
            raw_b, _ = _safe_get_bytes(pub_url, client=client, resolver=resolver)
            return raw_b, ".csv"
        pub_url = f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/export?format=xlsx"
        raw_b, _ = _safe_get_bytes(pub_url, client=client, resolver=resolver)
        return raw_b, ".xlsx"

    if mode == "service_account":
        return _fetch_via_service_account()
    if mode == "public":
        return _fetch_via_public_link()

    try:
        return _fetch_via_public_link()
    except PermissionError:
        if sa_status["configured"]:
            return _fetch_via_service_account()
        raise

def count_payload_rows(raw_bytes: bytes, ext: str) -> int:
    try:
        if ext == ".csv":
            txt = raw_bytes.decode("utf-8-sig", errors="replace")
            rows = [r for r in csv.reader(io.StringIO(txt)) if any(str(c).strip() for c in r)]
            return max(0, len(rows) - 1)
        if ext == ".xlsx":
            from openpyxl import load_workbook
            wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
            total = 0
            try:
                for ws in wb.worksheets:
                    r_cnt = sum(1 for r in ws.iter_rows(values_only=True) if any(v is not None and str(v).strip() for v in r))
                    total += max(0, r_cnt - 1)
            finally:
                wb.close()
            return total
    except Exception:
        pass
    return 0

def list_spreadsheet_tabs(
    sheet_url: str,
    *,
    auth_mode: str = "auto",
    client: httpx.Client | None = None,
    resolver=None,
) -> dict[str, Any]:
    """ดึงรายชื่อแท็บชีต (Worksheets) ทั้งหมดในไฟล์ Google Sheets เพื่อให้ผู้ใช้คลิกเลือกก่อนซิงก์"""
    parsed = parse_google_sheet_url(sheet_url)
    spreadsheet_id = parsed["spreadsheet_id"]
    url_gid = parsed["gid"]
    mode = (auth_mode or "auto").strip().lower()
    sa_status = get_service_account_status()

    def _tabs_via_service_account() -> dict[str, Any]:
        token = get_service_account_access_token(client=client, resolver=resolver)
        meta_url = (
            f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}"
            f"?fields=properties.title,sheets.properties"
        )
        raw_meta, _ = _safe_get_bytes(
            meta_url,
            headers={"Authorization": f"Bearer {token}"},
            client=client,
            resolver=resolver,
        )
        meta_obj = json.loads(raw_meta.decode("utf-8"))
        doc_title = str((meta_obj.get("properties") or {}).get("title") or "").strip()
        tabs = []
        for sh in meta_obj.get("sheets") or []:
            p = sh.get("properties") or {}
            if p.get("hidden"):
                continue
            tabs.append({
                "title": str(p.get("title") or ""),
                "gid": str(p.get("sheetId", "")),
            })
        return {"spreadsheet_id": spreadsheet_id, "document_title": doc_title, "url_gid": url_gid, "tabs": tabs}

    def _tabs_via_public() -> dict[str, Any]:
        from openpyxl import load_workbook

        pub_xlsx_url = f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/export?format=xlsx"
        raw_xlsx, _ = _safe_get_bytes(pub_xlsx_url, client=client, resolver=resolver)
        wb = load_workbook(io.BytesIO(raw_xlsx), read_only=True, data_only=True)
        try:
            tabs = [
                {"title": ws.title, "gid": ""}
                for ws in wb.worksheets
                if getattr(ws, "sheet_state", "visible") == "visible"
            ]
            if not tabs:
                tabs = [{"title": ws.title, "gid": ""} for ws in wb.worksheets]
        finally:
            wb.close()
        return {"spreadsheet_id": spreadsheet_id, "document_title": "", "url_gid": url_gid, "tabs": tabs}

    if mode == "service_account":
        return _tabs_via_service_account()
    if mode == "public":
        return _tabs_via_public()

    try:
        return _tabs_via_public()
    except PermissionError:
        if sa_status["configured"]:
            return _tabs_via_service_account()
        raise

# ---------------------------------------------------------------
# 4. ซิงก์เข้า KnowledgeBase + TableStore โดยรักษารหัสตารางและคอลัมน์บรรยายเดิม
# ---------------------------------------------------------------
def sync_sheet_source(
    kb,
    source_id: str,
    *,
    force: bool = False,
    client: httpx.Client | None = None,
    resolver=None,
) -> dict[str, Any]:
    ensure_sheets_table()
    with db() as c:
        src = c.execute("SELECT * FROM google_sheet_sources WHERE id = ?", (source_id,)).fetchone()
    if not src:
        raise ValueError("ไม่พบรายการเชื่อมต่อ Google Sheets นี้")

    doc_id = src["doc_id"]
    now = time.time()
    interval_sec = max(1, int(src["sync_interval_hours"] or 24)) * 3600

    try:
        raw_bytes, ext = fetch_sheet_payload(
            src["spreadsheet_id"],
            gid=src["gid"],
            sheet_name=src["sheet_name"],
            auth_mode=src["auth_mode"],
            client=client,
            resolver=resolver,
        )
        digest = hashlib.sha256(raw_bytes).hexdigest()
        row_cnt = count_payload_rows(raw_bytes, ext)

        with db() as c:
            existing_doc = c.execute(
                "SELECT id, stored_path, status, sha256 FROM documents WHERE id = ?",
                (doc_id,),
            ).fetchone()

        # หากเนื้อหาตารางเหมือนเดิมเป๊ะและสถานะเอกสารเป็น ready อยู่แล้ว ข้ามการ Embed ใหม่ทันที
        if (
            not force
            and existing_doc
            and existing_doc["status"] == "ready"
            and existing_doc["sha256"] == digest
        ):
            with db() as c:
                c.execute(
                    "UPDATE google_sheet_sources SET last_synced_at = ?, next_sync_at = ?, "
                    "last_status = 'unchanged', last_error = '', row_count = ?, updated_at = ? WHERE id = ?",
                    (now, now + interval_sec if src["sync_enabled"] else None, row_cnt, now, source_id),
                )
            return {"id": source_id, "doc_id": doc_id, "action": "unchanged", "rows": row_cnt}

        # จดจำรายชื่อคอลัมน์ข้อความยาว (narrative) ที่แอดมินเคยติ๊กเลือกไว้ก่อนเขียนทับตาราง
        saved_narratives: dict[str, list[str]] = {}
        try:
            for tm in kb.tables.list_tables_meta():
                if tm.get("doc_id") == doc_id and tm.get("narrative"):
                    saved_narratives[tm["name"]] = list(tm["narrative"])
        except Exception:
            pass

        os.makedirs(kb.upload_dir, mode=0o700, exist_ok=True)
        new_path = os.path.join(kb.upload_dir, f"{uuid.uuid4().hex}{ext}")
        with open(new_path, "wb") as f:
            f.write(raw_bytes)
        os.chmod(new_path, 0o600)

        base_title = re.sub(r"\.(csv|xlsx)$", "", src["title"], flags=re.I).strip() or "Google_Sheets"
        display_filename = clean_filename(f"{base_title}{ext}")
        old_path = existing_doc["stored_path"] if existing_doc else None

        with db() as c:
            if existing_doc:
                c.execute(
                    "UPDATE documents SET filename = ?, source_url = ?, stored_path = ?, "
                    "size_bytes = ?, sha256 = ?, status = 'processing', error = NULL, updated_at = ? "
                    "WHERE id = ?",
                    (display_filename, src["sheet_url"], new_path, len(raw_bytes), digest, now, doc_id),
                )
            else:
                c.execute(
                    "INSERT INTO documents (id, owner_id, filename, kind, source_url, stored_path, "
                    "size_bytes, sha256, status, note, created_at, updated_at) "
                    "VALUES (?, ?, ?, 'sheet', ?, ?, ?, ?, 'processing', ?, ?, ?)",
                    (
                        doc_id,
                        src["owner_id"],
                        display_filename,
                        src["sheet_url"],
                        new_path,
                        len(raw_bytes),
                        digest,
                        "Google Sheets Sync",
                        now,
                        now,
                    ),
                )

        if old_path and old_path != new_path:
            try:
                os.remove(old_path)
            except FileNotFoundError:
                pass

        def _ingest_and_restore():
            kb._ingest(doc_id)
            # คืนค่าคอลัมน์ narrative ที่แอดมินเคยปรับแต่งเอง (ถ้ามี)
            for tbl_name, narr_cols in saved_narratives.items():
                try:
                    cur_meta = next((m for m in kb.tables.list_tables_meta() if m["name"] == tbl_name), None)
                    if cur_meta and set(cur_meta.get("narrative") or []) != set(narr_cols):
                        kb.update_table_narrative(tbl_name, narr_cols)
                except Exception:
                    pass

        kb._executor.submit(_ingest_and_restore)

        action = "updated" if existing_doc else "added"
        with db() as c:
            c.execute(
                "UPDATE google_sheet_sources SET last_synced_at = ?, next_sync_at = ?, "
                "last_status = ?, last_error = '', last_sha256 = ?, row_count = ?, updated_at = ? WHERE id = ?",
                (
                    now,
                    now + interval_sec if src["sync_enabled"] else None,
                    action,
                    digest,
                    row_cnt,
                    now,
                    source_id,
                ),
            )
        return {"id": source_id, "doc_id": doc_id, "action": action, "rows": row_cnt}

    except Exception as e:
        err_msg = str(e)
        with db() as c:
            c.execute(
                "UPDATE google_sheet_sources SET last_synced_at = ?, next_sync_at = ?, "
                "last_status = 'failed', last_error = ?, updated_at = ? WHERE id = ?",
                (now, now + interval_sec if src["sync_enabled"] else None, err_msg[:400], now, source_id),
            )
        raise

def list_sheet_sources(kb=None) -> list[dict[str, Any]]:
    ensure_sheets_table()
    with db() as c:
        rows = c.execute(
            "SELECT s.*, d.status AS doc_status, d.error AS doc_error, "
            "d.note AS doc_note, d.chunks AS doc_chunks "
            "FROM google_sheet_sources s "
            "LEFT JOIN documents d ON d.id = s.doc_id "
            "ORDER BY s.created_at DESC"
        ).fetchall()
    prog_map = getattr(kb, "_progress", {}) if kb is not None else {}
    out = []
    for r in rows:
        item = dict(r)
        item["sync_enabled"] = bool(item.get("sync_enabled"))
        item["table_prefix"] = f"t_{item['doc_id'][:10]}_"
        item["sheet_names"] = parse_sheet_names(item.get("sheet_name") or "")
        if item.get("doc_status") == "processing":
            item["progress"] = prog_map.get(
                item["doc_id"],
                {"percent": 15, "label": "กำลังนำเข้าตาราง SQL..."},
            )
        out.append(item)
    return out

# ---------------------------------------------------------------
# 5. Background Scheduler สำหรับ Auto-Sync ตามรอบเวลา
# ---------------------------------------------------------------
def ensure_sheets_sync_daemon(app) -> None:
    global _auto_sheets_started
    if _auto_sheets_started:
        return
    with _auto_sheets_lock:
        if _auto_sheets_started:
            return
        _auto_sheets_started = True

        def _loop() -> None:
            while True:
                time.sleep(60)
                try:
                    kb = getattr(app.state, "kb", None)
                    if kb is None:
                        continue
                    ensure_sheets_table()
                    now_ts = time.time()
                    with db() as c:
                        due_rows = c.execute(
                            "SELECT id FROM google_sheet_sources "
                            "WHERE sync_enabled = 1 AND next_sync_at IS NOT NULL AND next_sync_at <= ?",
                            (now_ts,),
                        ).fetchall()
                    for r in due_rows:
                        try:
                            sync_sheet_source(kb, r["id"], force=False)
                        except Exception as sync_err:
                            log.warning(
                                "sheets_autosync_item_failed",
                                extra={"fields": {"id": r["id"], "err": str(sync_err)}},
                            )
                except Exception as loop_err:
                    log.warning("sheets_autosync_loop_error", extra={"fields": {"err": str(loop_err)}})

        threading.Thread(target=_loop, daemon=True, name="sheets-sync-scheduler").start()


# ---------------------------------------------------------------
# 6. FastAPI Endpoints (/web/sheets/*) — ตรวจสิทธิ์ RBAC ครบทุกเส้น
# ---------------------------------------------------------------
class SheetCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    sheet_url: str = Field(min_length=10, max_length=600)
    gid: str = Field(default="", max_length=32)
    sheet_name: str = Field(default="", max_length=2000)
    sheet_names: list[str] = Field(default_factory=list, max_length=100)
    sync_all_tabs: bool = False
    auth_mode: str = Field(default="auto", pattern="^(auto|public|service_account)$")
    sync_enabled: bool = False
    sync_interval_hours: int = Field(default=24, ge=1, le=720)

class SheetScheduleUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=120)
    sync_enabled: bool = False
    sync_interval_hours: int = Field(default=24, ge=1, le=720)


class ServiceAccountSaveRequest(BaseModel):
    service_account_json: str = Field(min_length=20, max_length=20000)


@sheets_router.get("")
def api_list_sheets(request: Request, user: dict = Depends(current_user)) -> dict:
    ensure_sheets_sync_daemon(request.app)
    can_manage = is_kb_editor_or_admin(user)
    if not can_manage:
        return {"can_manage": False, "sources": [], "service_account": {"configured": False}}
    return {
        "can_manage": True,
        "is_admin": user.get("role") == "admin" or bool(user.get("is_admin")),
        "sources": list_sheet_sources(getattr(request.app.state, "kb", None)),
        "service_account": get_service_account_status(),
    }



@sheets_router.post("")
def api_add_sheet(
    body: SheetCreateRequest,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    require_kb_editor_or_admin(user)
    ensure_sheets_sync_daemon(request.app)
    kb = request.app.state.kb

    try:
        parsed = parse_google_sheet_url(body.sheet_url)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    if body.sync_all_tabs:
        stored_sheet_name = ""
        use_gid = ""
    elif body.sheet_names:
        stored_sheet_name = encode_sheet_names(body.sheet_names)
        use_gid = ""
    else:
        stored_sheet_name = body.sheet_name.strip()
        use_gid = body.gid.strip() or ("" if stored_sheet_name else parsed["gid"])

    if use_gid and not use_gid.isdigit():
        raise HTTPException(status_code=422, detail="รหัส gid ต้องเป็นตัวเลขเท่านั้น")


    source_id = uuid.uuid4().hex
    doc_id = uuid.uuid4().hex
    now = time.time()
    next_sync = now + int(body.sync_interval_hours) * 3600 if body.sync_enabled else None

    ensure_sheets_table()
    with db() as c:
        c.execute(
            """INSERT INTO google_sheet_sources
               (id, doc_id, owner_id, title, sheet_url, spreadsheet_id, gid, sheet_name,
                auth_mode, sync_enabled, sync_interval_hours, next_sync_at, last_status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'syncing', ?, ?)""",
            (
                source_id,
                doc_id,
                user["id"],
                body.title.strip(),
                body.sheet_url.strip(),
                parsed["spreadsheet_id"],
                use_gid,
                stored_sheet_name,
                body.auth_mode,
                int(body.sync_enabled),
                int(body.sync_interval_hours),
                next_sync,
                now,
                now,
            ),
        )

    try:
        res = sync_sheet_source(kb, source_id, force=True)
        return {"ok": True, **res, "sources": list_sheet_sources()}
    except PermissionError as e:
        with db() as c:
            c.execute("DELETE FROM google_sheet_sources WHERE id = ?", (source_id,))
        raise HTTPException(status_code=403, detail=str(e))
    except BlockedBySSRF as e:
        with db() as c:
            c.execute("DELETE FROM google_sheet_sources WHERE id = ?", (source_id,))
        raise HTTPException(status_code=422, detail=f"ไม่อนุญาต URL นี้: {e}")
    except Exception as e:
        with db() as c:
            c.execute("DELETE FROM google_sheet_sources WHERE id = ?", (source_id,))
        raise HTTPException(status_code=422, detail=str(e))


@sheets_router.post("/{source_id}/sync")
def api_sync_sheet_now(
    source_id: str,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    require_kb_editor_or_admin(user)
    kb = request.app.state.kb
    try:
        res = sync_sheet_source(kb, source_id, force=True)
        return {"ok": True, **res, "sources": list_sheet_sources()}
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"ซิงก์ไม่สำเร็จ: {e}")


@sheets_router.patch("/{source_id}")
def api_update_sheet_schedule(
    source_id: str,
    body: SheetScheduleUpdateRequest,
    user: dict = Depends(current_user),
) -> dict:
    require_kb_editor_or_admin(user)
    ensure_sheets_table()
    now = time.time()
    next_sync = now + int(body.sync_interval_hours) * 3600 if body.sync_enabled else None
    with db() as c:
        row = c.execute("SELECT id, title FROM google_sheet_sources WHERE id = ?", (source_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="ไม่พบรายการ Google Sheets นี้")
        new_title = body.title.strip() if (body.title and body.title.strip()) else row["title"]
        c.execute(
            "UPDATE google_sheet_sources SET title = ?, sync_enabled = ?, sync_interval_hours = ?, "
            "next_sync_at = ?, updated_at = ? WHERE id = ?",
            (new_title, int(body.sync_enabled), int(body.sync_interval_hours), next_sync, now, source_id),
        )
    return {"ok": True, "sources": list_sheet_sources()}


@sheets_router.delete("/{source_id}")
def api_delete_sheet_source(
    source_id: str,
    request: Request,
    user: dict = Depends(current_user),
) -> dict:
    require_kb_editor_or_admin(user)
    kb = request.app.state.kb
    ensure_sheets_table()
    with db() as c:
        row = c.execute("SELECT doc_id FROM google_sheet_sources WHERE id = ?", (source_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="ไม่พบรายการ Google Sheets นี้")
        doc_id = row["doc_id"]
        c.execute("DELETE FROM google_sheet_sources WHERE id = ?", (source_id,))

    kb.delete_document(doc_id)
    delete_doc_from_fts(doc_id)
    return {"deleted": source_id, "sources": list_sheet_sources()}


@sheets_router.put("/service-account")
def api_save_service_account(
    body: ServiceAccountSaveRequest,
    user: dict = Depends(current_user),
) -> dict:
    """เฉพาะ Admin เท่านั้นที่บันทึกหรือเปลี่ยนคีย์ Google Service Account JSON ได้"""
    require_admin(user)
    try:
        sa = parse_service_account_json(body.service_account_json)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    upsert_api_connection(
        SERVICE_ACCOUNT_CONN_ID,
        name=f"Google Sheets Service Account ({sa['client_email']})",
        category="google_sheets",
        url=sa["token_uri"],
        api_key=body.service_account_json.strip(),
        api_type="Google OAuth2 Service Account (Read-Only)",
        default_model=sa["project_id"],
    )
    return {"ok": True, "service_account": get_service_account_status()}


@sheets_router.delete("/service-account")
def api_remove_service_account(user: dict = Depends(current_user)) -> dict:
    require_admin(user)
    from db import delete_api_connection
    delete_api_connection(SERVICE_ACCOUNT_CONN_ID)
    return {"ok": True, "service_account": get_service_account_status()}


class SheetTabsPreviewRequest(BaseModel):
    sheet_url: str = Field(min_length=10, max_length=600)
    auth_mode: str = Field(default="auto", pattern="^(auto|public|service_account)$")


@sheets_router.post("/tabs")
def api_preview_sheet_tabs(
    body: SheetTabsPreviewRequest,
    user: dict = Depends(current_user),
) -> dict:
    """ดึงรายชื่อแท็บชีตทั้งหมดในไฟล์ Google Sheets มาแสดงให้ผู้ใช้เลือกก่อนซิงก์"""
    require_kb_editor_or_admin(user)
    try:
        return list_spreadsheet_tabs(body.sheet_url, auth_mode=body.auth_mode)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"ไม่สามารถดึงรายชื่อแท็บชีตได้: {e}")
