"""external_db.py - Direct External Database Connector แบบ Read-Only 100% (Phase 3 Round 3)
รองรับ PostgreSQL, MySQL/MariaDB, SQL Server, Oracle และ SQLite ภายนอก
มาตรฐานความปลอดภัย:
1. Read-Only Session Enforcement + Hard Query Timeout (8 วินาที) + Rollback เสมอ
2. SQL Guard อนุญาตเฉพาะ SELECT / WITH คำสั่งเดียว และบังคับตรวจ Table/View Allowlist ที่ Admin ติ๊กเลือกเท่านั้น
3. Unified PDPA & RBAC 3 ระดับ: จำกัดแถวดิบ 10 แถวสำหรับ User ทั่วไป (Aggregate 50 แถว) + พราง PII อัตโนมัติ"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

from fastapi import APIRouter, Depends, HTTPException, Request
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from agents.tools import (
    _AGGREGATE_SQL_RE,
    _PII_COL_KEYWORDS,
    _is_pii_column_name,
    _mask_pii_in_text_patterns,
    _mask_single_pii_value,
    is_privileged_table_access,
)
from db import (
    db,
    get_table_column_descriptions,
    set_table_column_descriptions,
)
from providers import get_env
from web import current_user, is_kb_editor_or_admin, require_admin, require_kb_editor_or_admin

log = logging.getLogger("agent-api")

ext_db_router = APIRouter(prefix="/web/ext-db", tags=["external-db"])

EXT_DB_QUERY_TIMEOUT = 8
EXT_DB_MAX_SQL_CHARS = 4000

EXT_DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS external_db_sources (
    id             TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    db_type        TEXT NOT NULL DEFAULT 'postgresql',
    conn_uri       TEXT NOT NULL,
    allowed_tables TEXT NOT NULL DEFAULT '[]',
    description    TEXT NOT NULL DEFAULT '',
    enabled        INTEGER NOT NULL DEFAULT 1,
    created_at     REAL NOT NULL,
    updated_at     REAL NOT NULL
);
"""

_FORBIDDEN_SQL_KEYWORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|CREATE|REPLACE|GRANT|REVOKE|ATTACH|DETACH|"
    r"COPY|CALL|EXEC|EXECUTE|MERGE|UPSERT|VACUUM|PRAGMA|INTO\s+OUTFILE|INTO\s+DUMPFILE|"
    r"LOAD_FILE|PG_SLEEP|SLEEP|WAITFOR|BENCHMARK|INFORMATION_SCHEMA|PG_CATALOG|"
    r"SQLITE_MASTER|SQLITE_SCHEMA|SYS\.|MSDB\.)\b",
    re.I,
)
_SQL_COMMENT_RE = re.compile(r"(--[^\r\n]*|/\*[\s\S]*?\*/)")
_CTE_NAME_RE = re.compile(r"(?:\bWITH(?:\s+RECURSIVE)?|,)\s*([A-Za-z_][A-Za-z0-9_]*)\s+AS\s*\(", re.I)
_FROM_JOIN_TABLE_RE = re.compile(
    r"\b(?:FROM|JOIN)\s+((?:\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[A-Za-z0-9_$\u0E00-\u0E7F]+)"
    r"(?:\s*\.\s*(?:\"[^\"]+\"|`[^`]+`|\[[^\]]+\]|[A-Za-z0-9_$\u0E00-\u0E7F]+))?)",
    re.I,
)


def ensure_ext_db_table(conn: sqlite3.Connection | None = None) -> None:
    if conn is not None:
        conn.executescript(EXT_DB_SCHEMA)
        return
    with db() as c:
        c.executescript(EXT_DB_SCHEMA)


def mask_conn_uri(uri: str) -> str:
    """ซ่อนรหัสผ่านใน Connection URI ก่อนส่งออกแสดงบนหน้าเว็บ Admin/Editor"""
    raw = (uri or "").strip()
    if not raw:
        return ""
    try:
        p = urlparse(raw)
        if p.password:
            user_part = p.username or ""
            host_part = p.hostname or ""
            port_part = f":{p.port}" if p.port else ""
            masked_netloc = f"{user_part}:••••••••@{host_part}{port_part}"
            return urlunparse((p.scheme, masked_netloc, p.path, p.params, p.query, p.fragment))
    except Exception:
        pass
    return re.sub(r"(://[^:/@]+:)([^@]+)(@)", r"\1••••••••\3", raw)


def _normalize_sqlalchemy_uri(db_type: str, raw_uri: str) -> str:
    """ปรับ Scheme ของ URI ให้ตรงกับไดรเวอร์ SQLAlchemy ที่ติดตั้งอยู่ และป้องกันการแอบเปิดฐานข้อมูลระบบภายใน"""
    uri = (raw_uri or "").strip()
    if not uri:
        raise ValueError("กรุณาระบุ Connection URI ของฐานข้อมูล")

    if uri.startswith("postgres://"):
        uri = "postgresql+psycopg://" + uri[len("postgres://") :]
    elif uri.startswith("postgresql://"):
        uri = "postgresql+psycopg://" + uri[len("postgresql://") :]
    elif uri.startswith("mysql://"):
        uri = "mysql+pymysql://" + uri[len("mysql://") :]
    elif uri.startswith("mariadb://"):
        uri = "mysql+pymysql://" + uri[len("mariadb://") :]

    # ความปลอดภัยสำคัญ: บล็อกการชี้ sqlite:// ไปยังไฟล์ฐานข้อมูลระบบภายใน (app.sqlite / memory.sqlite / tables.sqlite)
    if uri.lower().startswith("sqlite"):
        parsed = urlparse(uri)
        raw_p = (parsed.path or "").lstrip("/") if os.name == "nt" else (parsed.path or "")
        if uri.startswith("sqlite:///") and not uri.startswith("sqlite:////") and os.name != "nt":
            raw_p = uri[len("sqlite:///") :].split("?", 1)[0]
        if raw_p and raw_p != ":memory:":
            target_abs = Path(raw_p).resolve()
            protected = {
                Path(get_env("APP_DB", "./data/app.sqlite")).resolve(),
                Path(get_env("TABLES_DB", "./data/tables.sqlite")).resolve(),
                Path(get_env("CHECKPOINT_DB", "./data/memory.sqlite") or "./data/memory.sqlite").resolve(),
            }
            if target_abs in protected:
                raise ValueError("ไม่อนุญาตให้เชื่อมต่อไฟล์ฐานข้อมูลระบบภายในเป็น External DB")

    return uri


def _create_readonly_engine(db_type: str, conn_uri: str):
    from sqlalchemy import create_engine, event

    norm_uri = _normalize_sqlalchemy_uri(db_type, conn_uri)
    low = norm_uri.lower()
    connect_args: dict[str, Any] = {}

    if low.startswith("postgresql"):
        connect_args["connect_timeout"] = EXT_DB_QUERY_TIMEOUT
        connect_args["options"] = f"-c default_transaction_read_only=on -c statement_timeout={EXT_DB_QUERY_TIMEOUT * 1000}"
    elif low.startswith("mysql"):
        connect_args["connect_timeout"] = EXT_DB_QUERY_TIMEOUT
        connect_args["read_timeout"] = EXT_DB_QUERY_TIMEOUT
        connect_args["write_timeout"] = EXT_DB_QUERY_TIMEOUT
    elif low.startswith("sqlite"):
        connect_args["timeout"] = EXT_DB_QUERY_TIMEOUT

    engine = create_engine(norm_uri, pool_pre_ping=True, connect_args=connect_args)

    @event.listens_for(engine, "connect")
    def _enforce_ro_on_connect(dbapi_conn, _conn_record):
        cur = dbapi_conn.cursor()
        try:
            if low.startswith("sqlite"):
                cur.execute("PRAGMA query_only = ON")
            elif low.startswith("mysql"):
                cur.execute("SET SESSION TRANSACTION READ ONLY")
            elif low.startswith("postgresql"):
                cur.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
        except Exception:
            pass
        finally:
            try:
                cur.close()
            except Exception:
                pass

    return engine


# ---------------------------------------------------------------
# 1. ตรวจสอบความปลอดภัยของประโยค SQL และบังคับ Table Allowlist
# ---------------------------------------------------------------
def _strip_ident_quotes(ident: str) -> str:
    s = ident.strip()
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("`") and s.endswith("`")) or (s.startswith("[") and s.endswith("]")):
        return s[1:-1].strip()
    return s


def extract_referenced_tables(sql: str) -> list[str]:
    """ดึงรายชื่อตารางทั้งหมดที่ถูกอ้างใน FROM และ JOIN (ตัดชื่อ CTE ย่อยใน WITH ออก)"""
    no_comments = _SQL_COMMENT_RE.sub(" ", sql or "")
    # ลบข้อความใน '...' ชั่วคราวเพื่อไม่ให้คำว่า FROM ใน string literal ก่อกวน
    scrubbed = re.sub(r"'(?:''|[^'])*'", "''", no_comments)
    cte_names = {m.group(1).lower() for m in _CTE_NAME_RE.finditer(scrubbed)}

    found: list[str] = []
    for m in _FROM_JOIN_TABLE_RE.finditer(scrubbed):
        raw_ref = m.group(1).strip()
        if raw_ref.startswith("("):
            continue
        parts = [_strip_ident_quotes(p) for p in raw_ref.split(".") if p.strip()]
        full_norm = ".".join(parts)
        bare_norm = parts[-1]
        if bare_norm.lower() in cte_names:
            continue
        found.append(full_norm)
    return found


def validate_readonly_sql_and_allowlist(sql: str, allowed_tables: list[str]) -> str:
    clean = _SQL_COMMENT_RE.sub(" ", (sql or "")).strip().rstrip(";").strip()
    if not clean:
        raise ValueError("กรุณาระบุคำสั่ง SQL")
    if len(clean) > EXT_DB_MAX_SQL_CHARS:
        raise ValueError("คำสั่ง SQL ยาวเกินกำหนด")
    if ";" in re.sub(r"'(?:''|[^'])*'", "''", clean):
        raise ValueError("อนุญาตให้รันได้ครั้งละ 1 คำสั่ง SELECT เท่านั้น (ห้ามคั่นด้วย ;)")
    if not re.match(r"^\s*(SELECT|WITH)\b", clean, re.I):
        raise ValueError("อนุญาตเฉพาะคำสั่งอ่านข้อมูล (SELECT) เท่านั้น")
    if _FORBIDDEN_SQL_KEYWORDS.search(re.sub(r"'(?:''|[^'])*'", "''", clean)):
        raise ValueError("คำสั่ง SQL มีคีย์เวิร์ดที่ไม่อนุญาตตามนโยบาย Read-Only")

    if not allowed_tables:
        raise PermissionError("ฐานข้อมูลนี้ยังไม่ได้เปิดอนุญาตตารางใดๆ ใน Table Allowlist กรุณาให้ Admin ติ๊กเลือกตารางก่อน")

    allowed_lower = {t.strip().lower() for t in allowed_tables if t.strip()}
    allowed_bare = {t.strip().split(".")[-1].lower() for t in allowed_tables if t.strip()}

    ref_tables = extract_referenced_tables(clean)
    if not ref_tables:
        raise ValueError("คำสั่ง SELECT ต้องระบุชื่อตารางจากรายการที่ได้รับอนุญาต")

    for ref in ref_tables:
        ref_l = ref.lower()
        ref_b = ref.split(".")[-1].lower()
        if ref_l not in allowed_lower and ref_b not in allowed_bare:
            raise PermissionError(
                f"ไม่อนุญาตให้คิวรีตาราง '{ref}' (อนุญาตเฉพาะตารางใน Allowlist: {', '.join(allowed_tables)})"
            )
    return clean


# ---------------------------------------------------------------
# 2. สำรวจโครงสร้างตาราง (Introspection) และรันคิวรีพร้อมเกราะ PDPA
# ---------------------------------------------------------------
def introspect_database_tables(db_type: str, conn_uri: str) -> list[dict[str, Any]]:
    """ดึงรายชื่อตารางและ Database Views ทั้งหมด (สำหรับให้ Admin ติ๊กเลือกเข้า Allowlist)"""
    from sqlalchemy import inspect as sa_inspect

    engine = _create_readonly_engine(db_type, conn_uri)
    try:
        insp = sa_inspect(engine)
        out: list[dict[str, Any]] = []
        default_schema = insp.default_schema_name
        schemas = [default_schema] if default_schema else [None]
        try:
            for sc in insp.get_schema_names():
                if sc and sc.lower() not in ("information_schema", "pg_catalog", "pg_toast", "sys", "mysql", "performance_schema"):
                    if sc not in schemas:
                        schemas.append(sc)
        except Exception:
            pass

        seen: set[str] = set()
        for sc in schemas[:6]:
            for kind, getter in (("table", insp.get_table_names), ("view", insp.get_view_names)):
                try:
                    names = getter(schema=sc) if sc else getter()
                except Exception:
                    names = []
                for tname in names:
                    if tname.startswith("sqlite_"):
                        continue
                    qualified = f"{sc}.{tname}" if (sc and sc not in ("main", "public", "dbo")) else tname
                    if qualified in seen:
                        continue
                    seen.add(qualified)
                    cols = []
                    try:
                        raw_cols = insp.get_columns(tname, schema=sc) if sc else insp.get_columns(tname)
                        cols = [{"name": c["name"], "type": str(c.get("type") or "TEXT")} for c in raw_cols[:80]]
                    except Exception:
                        pass
                    out.append({"name": qualified, "kind": kind, "columns": cols})
        return out
    finally:
        engine.dispose()


def dict_key_for_ext_table(source_id: str, table_name: str) -> str:
    return f"extdb:{source_id}:{table_name}"


def describe_external_sources(include_samples: bool = True) -> str:
    """สรุปรายการฐานข้อมูลภายนอก ตารางใน Allowlist คำอธิบาย Data Dictionary และตัวอย่างข้อมูล (พราง PII สำหรับ User)"""
    ensure_ext_db_table()
    privileged = is_privileged_table_access()
    with db() as c:
        rows = c.execute(
            "SELECT * FROM external_db_sources WHERE enabled = 1 ORDER BY created_at ASC"
        ).fetchall()
    if not rows:
        return "ยังไม่มีการเชื่อมต่อฐานข้อมูลภายนอกที่เปิดใช้งาน"

    from sqlalchemy import inspect as sa_inspect, text as sa_text

    all_descs = get_table_column_descriptions()
    blocks: list[str] = []

    for r in rows:
        sid = r["id"]
        allowed = json.loads(r["allowed_tables"] or "[]")
        if not allowed:
            continue
        header_line = (
            f'ฐานข้อมูลภายนอก db_id="{sid}" ชื่อ "{r["name"]}" (ชนิด: {r["db_type"]})'
            + (f' — {r["description"]}' if r["description"] else "")
        )
        t_lines = [header_line]
        try:
            engine = _create_readonly_engine(r["db_type"], r["conn_uri"])
            try:
                insp = sa_inspect(engine)
                with engine.connect() as conn:
                    for tname in allowed[:20]:
                        sc, bare = (tname.split(".", 1) if "." in tname else (None, tname))
                        try:
                            cols = insp.get_columns(bare, schema=sc) if sc else insp.get_columns(bare)
                        except Exception:
                            cols = []
                        d_map = all_descs.get(dict_key_for_ext_table(sid, tname)) or {}
                        col_parts = []
                        for c_info in cols[:60]:
                            cn = c_info["name"]
                            ct = str(c_info.get("type") or "TEXT")
                            desc = d_map.get(cn)
                            col_parts.append(f'"{cn}" {ct}' + (f" [★คำอธิบาย: {desc}]" if desc else ""))
                        t_lines.append(f'  • ตาราง "{tname}" คอลัมน์: {", ".join(col_parts) or "(ไม่ทราบคอลัมน์)"}')

                        if include_samples:
                            try:
                                q_tbl = ".".join(f'"{p}"' for p in tname.split("."))
                                res = conn.execute(sa_text(f"SELECT * FROM {q_tbl}"))
                                s_rows = res.fetchmany(2)
                                res.close()
                                if s_rows:
                                    for sr in s_rows:
                                        formatted_cells = []
                                        for idx_c, val in enumerate(sr):
                                            cname = cols[idx_c]["name"] if idx_c < len(cols) else ""
                                            sval = "" if val is None else str(val)[:50].replace("\n", " ")
                                            if not privileged:
                                                sval = (
                                                    _mask_single_pii_value(sval, cname)
                                                    if _is_pii_column_name(cname)
                                                    else _mask_pii_in_text_patterns(sval)
                                                )
                                            formatted_cells.append(sval)
                                        t_lines.append("      ตัวอย่าง: " + " | ".join(formatted_cells))
                            except Exception:
                                pass
                    conn.rollback()
            finally:
                engine.dispose()
        except Exception as e:
            t_lines.append(f"  (ไม่สามารถอ่านโครงสร้างสดได้ชั่วคราว: {type(e).__name__})")

        blocks.append("\n".join(t_lines))

    return "\n\n".join(blocks) if blocks else "ยังไม่มีตารางที่เปิดอนุญาตใน External Database"


def execute_external_sql(source_id: str, sql: str) -> str:
    """รันคำสั่ง SELECT บนฐานข้อมูลภายนอกตาม db_id พร้อมบังคับ Allowlist, Timeout และเกราะ PDPA"""
    from sqlalchemy import text as sa_text

    ensure_ext_db_table()
    clean_id = (source_id or "").strip().lower()
    with db() as c:
        src = c.execute(
            "SELECT * FROM external_db_sources WHERE LOWER(id) = ? AND enabled = 1 LIMIT 1",
            (clean_id,),
        ).fetchone()
    if not src:
        return f"ไม่พบรหัสฐานข้อมูลภายนอก '{source_id}' กรุณาเรียก list_external_databases ก่อน"

    allowed_tables = json.loads(src["allowed_tables"] or "[]")
    try:
        safe_sql = validate_readonly_sql_and_allowlist(sql, allowed_tables)
    except (ValueError, PermissionError) as e:
        return f"ไม่อนุญาตให้รันคำสั่ง SQL นี้: {e}"

    privileged = is_privileged_table_access()
    is_agg = bool(_AGGREGATE_SQL_RE.search(safe_sql))
    max_rows = 50 if (privileged or is_agg) else 10

    engine = _create_readonly_engine(src["db_type"], src["conn_uri"])
    try:
        with engine.connect() as conn:
            if src["db_type"] == "sqlite":
                deadline = time.monotonic() + EXT_DB_QUERY_TIMEOUT
                raw_sqlite = conn.connection.dbapi_connection
                if raw_sqlite is not None:
                    raw_sqlite.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10000)
            result = conn.execute(sa_text(safe_sql))
            col_names = list(result.keys())
            fetched = result.fetchmany(max_rows + 1)
            result.close()
            conn.rollback()
    except Exception as e:
        return f"SQL error บนฐานข้อมูล '{src['name']}': {e}"
    finally:
        engine.dispose()

    if not col_names or not fetched:
        return "ผลลัพธ์: ไม่พบแถวข้อมูลที่ตรงตามเงื่อนไข"

    has_more = len(fetched) > max_rows
    rows = fetched[:max_rows]

    pii_indices = {i for i, cn in enumerate(col_names) if _is_pii_column_name(str(cn))}
    sql_mentions_pii = any(k in safe_sql.lower() for k in _PII_COL_KEYWORDS)

    md_lines = [
        f"[แหล่งที่มา: ฐานข้อมูล {src['name']}]",
        "| " + " | ".join(str(c) for c in col_names) + " |",
        "| " + " | ".join("---" for _ in col_names) + " |",
    ]
    for r in rows:
        cells = []
        for idx, raw_v in enumerate(r):
            sval = "" if raw_v is None else str(raw_v).replace("\n", " ").replace("|", "/").strip()
            if len(sval) > 220:
                sval = sval[:220] + "…"
            if not privileged:
                cname = str(col_names[idx])
                if idx in pii_indices:
                    sval = _mask_single_pii_value(sval, cname)
                elif sql_mentions_pii and re.fullmatch(r"0?[2689]\d{7,8}", re.sub(r"\D", "", sval)):
                    sval = _mask_single_pii_value(sval, "phone")
                else:
                    sval = _mask_pii_in_text_patterns(sval)
            cells.append(sval)
        md_lines.append("| " + " | ".join(cells) + " |")

    if has_more:
        note = (
            f"\n*(หมายเหตุความปลอดภัยข้อมูลส่วนบุคคล: จำกัดการแสดงข้อมูลรายแถวสูงสุด {max_rows} รายการสำหรับผู้ใช้งานทั่วไป)*"
            if not privileged
            else f"\n*(แสดง {max_rows} แถวแรก หากต้องการสรุปภาพรวมให้ใช้ COUNT/SUM/GROUP BY)*"
        )
        md_lines.append(note)
    return "\n".join(md_lines)


def make_external_db_tools() -> list:
    """สร้าง LangChain Tools สำหรับคิวรีฐานข้อมูลภายนอกโดยตรง"""

    @tool
    def list_external_databases() -> str:
        """ดูรายชื่อฐานข้อมูลภายนอกขององค์กร (PostgreSQL/MySQL/SQL Server/SQLite) ที่เชื่อมต่อไว้
        พร้อมรหัส db_id รายชื่อตารางที่ได้รับอนุญาต (Allowlist) และคำอธิบายความหมายคอลัมน์"""
        return describe_external_sources(include_samples=True)

    @tool
    def query_external_database(db_id: str, sql: str) -> str:
        """รันคำสั่ง SELECT แบบอ่านอย่างเดียวบนฐานข้อมูลภายนอกที่ระบุด้วย db_id (เช่น 'db_a1b2c3d4')
        คิวรีได้เฉพาะตารางที่อยู่ใน Allowlist ของ db_id นั้นเท่านั้น ใช้สำหรับนับจำนวน รวมยอด จัดกลุ่ม หรือดึงรายงานสด"""
        return execute_external_sql(db_id, sql)

    return [list_external_databases, query_external_database]


# ---------------------------------------------------------------
# 3. FastAPI Endpoints (/web/ext-db/*) สำหรับหน้าตั้งค่า Connections & Data Dictionary
# ---------------------------------------------------------------
class ExtDbTestRequest(BaseModel):
    source_id: str = ""
    db_type: str = Field(default="postgresql", pattern="^(postgresql|mysql|mssql|oracle|sqlite)$")
    conn_uri: str = Field(default="", max_length=1000)


class ExtDbUpsertRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    db_type: str = Field(default="postgresql", pattern="^(postgresql|mysql|mssql|oracle|sqlite)$")
    conn_uri: str = Field(default="", max_length=1000)
    allowed_tables: list[str] = Field(default_factory=list, max_length=200)
    description: str = Field(default="", max_length=300)
    enabled: bool = True


class ExtDbDictSaveRequest(BaseModel):
    table_name: str = Field(min_length=1, max_length=160)
    descriptions: dict[str, str] = Field(default_factory=dict)


def _serialize_ext_sources_for_ui() -> list[dict[str, Any]]:
    ensure_ext_db_table()
    all_descs = get_table_column_descriptions()
    with db() as c:
        rows = c.execute("SELECT * FROM external_db_sources ORDER BY created_at DESC").fetchall()
    out = []
    for r in rows:
        sid = r["id"]
        allowed = json.loads(r["allowed_tables"] or "[]")
        table_dicts = {
            t: (all_descs.get(dict_key_for_ext_table(sid, t)) or {})
            for t in allowed
        }
        out.append({
            "id": sid,
            "name": r["name"],
            "db_type": r["db_type"],
            "masked_uri": mask_conn_uri(r["conn_uri"]),
            "allowed_tables": allowed,
            "description": r["description"] or "",
            "enabled": bool(r["enabled"]),
            "table_descriptions": table_dicts,
            "updated_at": r["updated_at"],
        })
    return out


@ext_db_router.get("")
def api_list_ext_dbs(user: dict = Depends(current_user)) -> dict:
    require_kb_editor_or_admin(user)
    return {
        "is_admin": user.get("role") == "admin" or bool(user.get("is_admin")),
        "sources": _serialize_ext_sources_for_ui(),
    }


@ext_db_router.post("/test")
def api_test_and_introspect_ext_db(body: ExtDbTestRequest, user: dict = Depends(current_user)) -> dict:
    """ทดสอบเชื่อมต่อฐานข้อมูลภายนอกแบบ Read-Only และดึงรายชื่อตารางทั้งหมดมาให้แอดมินติ๊ก Allowlist"""
    require_admin(user)
    ensure_ext_db_table()
    use_uri = body.conn_uri.strip()
    use_type = body.db_type
    if (not use_uri or "••••" in use_uri) and body.source_id:
        with db() as c:
            row = c.execute("SELECT db_type, conn_uri FROM external_db_sources WHERE id = ?", (body.source_id,)).fetchone()
            if row:
                use_uri = row["conn_uri"]
                use_type = row["db_type"]
    if not use_uri:
        raise HTTPException(status_code=422, detail="กรุณาระบุ Connection URI ก่อนทดสอบ")

    t0 = time.perf_counter()
    try:
        tables = introspect_database_tables(use_type, use_uri)
        ms = max(1, int((time.perf_counter() - t0) * 1000))
        return {"ok": True, "ms": ms, "tables": tables}
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"เชื่อมต่อฐานข้อมูลไม่สำเร็จ: {e}")


@ext_db_router.post("")
def api_create_ext_db(body: ExtDbUpsertRequest, user: dict = Depends(current_user)) -> dict:
    require_admin(user)
    ensure_ext_db_table()
    try:
        _normalize_sqlalchemy_uri(body.db_type, body.conn_uri)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    sid = "db_" + uuid.uuid4().hex[:8]
    now = time.time()
    clean_allowed = list(dict.fromkeys(t.strip() for t in body.allowed_tables if t and t.strip()))
    with db() as c:
        c.execute(
            """INSERT INTO external_db_sources
               (id, name, db_type, conn_uri, allowed_tables, description, enabled, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                sid,
                body.name.strip(),
                body.db_type,
                body.conn_uri.strip(),
                json.dumps(clean_allowed, ensure_ascii=False),
                body.description.strip(),
                int(body.enabled),
                now,
                now,
            ),
        )
    return {"ok": True, "id": sid, "sources": _serialize_ext_sources_for_ui()}


@ext_db_router.put("/{source_id}")
def api_update_ext_db(source_id: str, body: ExtDbUpsertRequest, user: dict = Depends(current_user)) -> dict:
    require_admin(user)
    ensure_ext_db_table()
    now = time.time()
    clean_allowed = list(dict.fromkeys(t.strip() for t in body.allowed_tables if t and t.strip()))
    with db() as c:
        existing = c.execute("SELECT * FROM external_db_sources WHERE id = ?", (source_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="ไม่พบรายการฐานข้อมูลภายนอกนี้")
        new_uri = existing["conn_uri"]
        if body.conn_uri.strip() and "••••" not in body.conn_uri:
            try:
                _normalize_sqlalchemy_uri(body.db_type, body.conn_uri)
            except ValueError as e:
                raise HTTPException(status_code=422, detail=str(e))
            new_uri = body.conn_uri.strip()

        c.execute(
            """UPDATE external_db_sources
               SET name = ?, db_type = ?, conn_uri = ?, allowed_tables = ?,
                   description = ?, enabled = ?, updated_at = ?
               WHERE id = ?""",
            (
                body.name.strip(),
                body.db_type,
                new_uri,
                json.dumps(clean_allowed, ensure_ascii=False),
                body.description.strip(),
                int(body.enabled),
                now,
                source_id,
            ),
        )
    return {"ok": True, "id": source_id, "sources": _serialize_ext_sources_for_ui()}


@ext_db_router.get("/{source_id}/columns")
def api_get_ext_db_allowed_columns(source_id: str, user: dict = Depends(current_user)) -> dict:
    """ดึงรายชื่อคอลัมน์เฉพาะตารางที่อยู่ใน Allowlist เพื่อแสดงช่องกรอก Data Dictionary (รองรับทั้ง Admin & Editor)"""
    require_kb_editor_or_admin(user)
    ensure_ext_db_table()
    with db() as c:
        src = c.execute("SELECT * FROM external_db_sources WHERE id = ?", (source_id,)).fetchone()
    if not src:
        raise HTTPException(status_code=404, detail="ไม่พบฐานข้อมูลนี้")
    allowed = set(json.loads(src["allowed_tables"] or "[]"))
    try:
        all_tbls = introspect_database_tables(src["db_type"], src["conn_uri"])
        filtered = [t for t in all_tbls if t["name"] in allowed]
        all_descs = get_table_column_descriptions()
        for t in filtered:
            t["descriptions"] = all_descs.get(dict_key_for_ext_table(source_id, t["name"])) or {}
        return {"tables": filtered}
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"ดึงข้อมูลคอลัมน์ไม่สำเร็จ: {e}")


@ext_db_router.put("/{source_id}/dictionary")
def api_save_ext_db_dictionary(
    source_id: str,
    body: ExtDbDictSaveRequest,
    user: dict = Depends(current_user),
) -> dict:
    require_kb_editor_or_admin(user)
    set_table_column_descriptions(dict_key_for_ext_table(source_id, body.table_name.strip()), body.descriptions)
    return {"ok": True, "sources": _serialize_ext_sources_for_ui()}


@ext_db_router.delete("/{source_id}")
def api_delete_ext_db(source_id: str, user: dict = Depends(current_user)) -> dict:
    require_admin(user)
    ensure_ext_db_table()
    with db() as c:
        c.execute("DELETE FROM external_db_sources WHERE id = ?", (source_id,))
        c.execute("DELETE FROM table_column_descriptions WHERE table_name LIKE ?", (f"extdb:{source_id}:%",))
    return {"deleted": source_id, "sources": _serialize_ext_sources_for_ui()}
