"""agents/tools.py - Tool ที่ Agent เรียกใช้ได้ (รวม Universal REST / CKAN Data.go.th API Tools)"""
import ast
import contextvars
import ipaddress
import json
import operator
import re
import socket
from urllib.parse import urlparse
from zoneinfo import ZoneInfoNotFoundError

import requests
from langchain_core.tools import tool

from agents.search import search_web
from providers import get_env
from rag_utils import format_docs, today_text

# ---- เครื่องคิดเลขแบบปลอดภัย (ไม่ใช้ eval) ----
_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod, ast.Pow: operator.pow,
    ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise ValueError("เลขชี้กำลังใหญ่เกินไป")
        return _OPS[type(node.op)](left, right)
    raise ValueError("รองรับเฉพาะตัวเลขและเครื่องหมาย + - * / // % **")


def _check_public_url(url: str) -> None:
    """ป้องกัน SSRF เมื่อ LLM ส่ง URL ภายนอกมาค้น Catalog"""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("รองรับเฉพาะ URL แบบ http/https ที่ถูกต้อง")
    for info in socket.getaddrinfo(parsed.hostname, None):
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError(f"ไม่อนุญาตให้เรียกเครือข่ายภายใน ({parsed.hostname})")


# ---- บริบทสิทธิ์ของผู้ใช้งานปัจจุบัน (True = Admin/Editor/CLI, False = User ทั่วไปบนเว็บ) ----
import threading

_PRIV_TLS = threading.local()
_PRIVILEGED_TABLE_ACCESS: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "privileged_table_access", default=True
)


def set_privileged_table_access(is_privileged: bool):
    """ตั้งค่าสิทธิ์ทั้งใน ContextVar และ Thread-Local (ป้องกัน LangChain create_agent แตก Thread ย่อยรัน Tool)"""
    prev_tls = getattr(_PRIV_TLS, "val", None)
    _PRIV_TLS.val = bool(is_privileged)
    ctx_tok = _PRIVILEGED_TABLE_ACCESS.set(bool(is_privileged))
    return (ctx_tok, prev_tls)


def reset_privileged_table_access(token) -> None:
    ctx_tok, prev_tls = token
    _PRIVILEGED_TABLE_ACCESS.reset(ctx_tok)
    if prev_tls is None:
        if hasattr(_PRIV_TLS, "val"):
            delattr(_PRIV_TLS, "val")
    else:
        _PRIV_TLS.val = prev_tls


def is_privileged_table_access() -> bool:
    tls_val = getattr(_PRIV_TLS, "val", None)
    if tls_val is not None:
        return bool(tls_val)
    return bool(_PRIVILEGED_TABLE_ACCESS.get())


# คอลัมน์ข้อมูลส่วนบุคคล (PII / PDPA) ที่ต้องพรางค่าอัตโนมัติเมื่อผู้ถามเป็น User ทั่วไป
_PII_COL_KEYWORDS = (
    "idcard", "id_card", "citizen", "national_id", "บัตรประชาชน", "เลขบัตร",
    "phone", "mobile", "tel", "เบอร์โทร", "โทรศัพท์", "เบอร์ติดต่อ",
    "email", "อีเมล",
    "contact_address", "address", "ที่อยู่",
    "contact_name", "ชื่อผู้ร้อง", "ผู้ร้อง", "ผู้ถูกร้อง", "ชื่อ_นามสกุล", "ชื่อ-นามสกุล",
    "fullname", "first_name", "last_name", "createdby", "เจ้าของเคส",
    "password", "secret", "token",
)
_AGGREGATE_SQL_RE = re.compile(r"\b(COUNT|SUM|AVG|MIN|MAX|GROUP\s+BY|DISTINCT)\b", re.I)
_THAI_HONORIFIC_NAME_RE = re.compile(
    r"(นาย|นางสาว|นาง|น\.ส\.|ด\.ช\.|ด\.ญ\.|ว่าที่\s*ร\.ต\.)\s*([ก-๙]{2,25})(?:\s+([ก-๙]{2,30}))?"
)


def _is_pii_column_name(col_name: str) -> bool:
    c = (col_name or "").strip().lower()
    if not c:
        return False
    # ยกเว้นคอลัมน์ที่เป็นสถานะหรือรายละเอียดการติดตามซึ่งไม่ใช่ชื่อคน
    if any(skip in c for skip in ("รายละเอียดการจัดการ", "เหตุผล", "ประเภท", "ช่องทาง", "วัตถุประสงค์")):
        return False
    return any(k in c for k in _PII_COL_KEYWORDS)


def _mask_single_pii_value(val: str, col_name: str = "") -> str:
    s = str(val if val is not None else "").strip()
    if not s or s in ("-", "None", "null", "NULL", "nan", "NaN"):
        return s
    cname = (col_name or "").lower()
    digits = re.sub(r"\D", "", s)
    # 1) เลขบัตรประชาชน 13 หลัก
    if len(digits) == 13 and ("idcard" in cname or "บัตร" in cname or len(s) <= 17):
        return f"{digits[0]}-{digits[1:4]}X-XXXXX-XX-{digits[-1]}"
    # 2) เบอร์โทรศัพท์ 8–10 หลัก (รวมกรณี Excel ตัดเลข 0 นำหน้าเหลือ 9 หลัก เช่น 889795274 -> 088-XXX-5274)
    if 8 <= len(digits) <= 10 and (
        any(k in cname for k in ("phone", "tel", "mobile", "โทร", "ติดต่อ"))
        or re.fullmatch(r"0?[2689]\d{7,8}", digits)
    ):
        norm_d = ("0" + digits) if (len(digits) == 9 and digits[0] in "689") else digits
        return f"{norm_d[:3]}-XXX-{norm_d[-4:]}"
    # 3) อีเมล
    if "@" in s:
        local, _, dom = s.partition("@")
        keep = local[:2] if len(local) > 2 else local[:1]
        return f"{keep}***@{dom}"
    # 4) ชื่อคน / ที่อยู่ / รหัสผู้ปฏิบัติงาน
    if len(s) <= 2:
        return s[:1] + "***"
    if len(s) <= 5:
        return s[:2] + "***"
    return f"{s[:2]}***{s[-1:]}"


def _mask_pii_in_text_patterns(text: str) -> str:
    """พรางข้อมูลส่วนบุคคลที่ปะปนอยู่ในข้อความบรรยายหรือ Vector Chunks (เลข 13 หลัก, เบอร์โทรไทยรวมที่ตัด 0 นำหน้า, อีเมล, คำนำหน้าชื่อคน และคู่ คอลัมน์: ค่า)"""
    if not text:
        return text
    out = text
    # 1) คู่ "ชื่อคอลัมน์: ค่า" ใน Vector Chunks ของตาราง เช่น "Contact_Name: วินิจ | Phone: 889795274"
    def _repl_kv(m: re.Match) -> str:
        k = m.group(1).strip()
        sep = m.group(2)
        v = m.group(3).strip()
        if _is_pii_column_name(k) and v:
            return f"{k}{sep}{_mask_single_pii_value(v, k)}"
        return m.group(0)

    out = re.sub(r"([A-Za-z0-9_ก-๙]{2,35})(\s*[:=]\s*)([^|\n\r,;]{1,80})", _repl_kv, out)

    # 2) เลขบัตรประชาชน 13 หลัก
    out = re.sub(r"(?<!\d)(\d)(\d{3})\d{8}(\d)(?!\d)", r"\1-\2X-XXXXX-XX-\3", out)

    # 3) เบอร์โทรศัพท์ไทย ทั้งมี 0 นำหน้า (08x-xxx-xxxx) และกรณี Excel ตัด 0 เหลือ 9 หลักขึ้นต้น 6,8,9 (เช่น 889795274)
    out = re.sub(r"(?<!\d)(0[2689]\d)[-\s]?\d{3}[-\s]?(\d{3,4})(?!\d)", r"\1-XXX-\2", out)
    out = re.sub(r"(?<![\dA-Za-z])([689]\d)\d{3}(\d{4})(?!\d)", r"0\1-XXX-\2", out)

    # 4) อีเมล
    out = re.sub(r"([A-Za-z0-9._%+-]{1,2})[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})", r"\1***@\2", out)

    # 5) ชื่อบุคคลที่มีคำนำหน้าชื่อภาษาไทย (เช่น น.ส.สุดาพร สมจิตร -> น.ส.สุ*** สม***)
    def _repl_thai_name(m: re.Match) -> str:
        prefix, fname, lname = m.group(1), m.group(2), m.group(3)
        f_mask = fname[:2] + "***"
        l_mask = (" " + lname[:2] + "***") if lname else ""
        return f"{prefix}{f_mask}{l_mask}"

    out = _THAI_HONORIFIC_NAME_RE.sub(_repl_thai_name, out)
    return out


def _query_sqlite_directly_with_masking(store, sql: str) -> str | None:
    """คิวรีจาก SQLite โดยตรงเพื่อรู้อินเด็กซ์และชื่อคอลัมน์จริง 100% (รองรับแม้ SELECT AS เปลี่ยนชื่อ หรือรูปแบบข้อความของ store.query ต่างกัน)"""
    import os
    import sqlite3

    db_file = (
        getattr(store, "db_path", None)
        or getattr(store, "path", None)
        or getattr(store, "_path", None)
        or get_env("TABLES_DB", "")
        or get_env("TABLES_DB_PATH", "./data/tables.sqlite")
    )
    if not db_file or not os.path.isfile(db_file):
        return None

    clean_sql = (sql or "").strip().rstrip(";")
    if not re.match(r"^\s*(SELECT|WITH)\b", clean_sql, re.I):
        return None

    is_agg = bool(_AGGREGATE_SQL_RE.search(clean_sql))
    max_rows = 50 if is_agg else 10

    try:
        uri = f"file:{os.path.abspath(db_file)}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=10)
        try:
            cur = conn.execute(clean_sql)
            raw_cols = [d[0] for d in (cur.description or [])]
            rows = cur.fetchmany(max_rows + 1)
        finally:
            conn.close()
    except Exception:
        return None

    if not raw_cols:
        return "ไม่พบข้อมูลที่ตรงตามเงื่อนไข"

    has_more = len(rows) > max_rows
    rows = rows[:max_rows]
    if not rows:
        return "ไม่พบแถวข้อมูลที่ตรงตามเงื่อนไข"

    # ซ่อนคอลัมน์ระบบ _row
    keep_indices = [i for i, c in enumerate(raw_cols) if str(c).lower() != "_row"]
    if not keep_indices:
        keep_indices = list(range(len(raw_cols)))

    # ตรวจทั้งชื่อคอลัมน์ผลลัพธ์และชื่อคอลัมน์ต้นทางในประโยค SQL เผื่อ LLM ใช้ AS ตั้งชื่อแฝง
    pii_indices = set()
    for i in keep_indices:
        cname = str(raw_cols[i])
        if _is_pii_column_name(cname):
            pii_indices.add(i)

    # หาก SQL มีการอ้างถึงคอลัมน์ PII ใน SELECT แต่ตั้ง Alias อื่น ให้ตรวจจับจากค่าข้อมูลด้วย
    sql_mentions_pii = any(k in clean_sql.lower() for k in _PII_COL_KEYWORDS)

    headers = [str(raw_cols[i]) for i in keep_indices]
    md_lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]

    for r in rows:
        cells_out = []
        for idx in keep_indices:
            raw_val = "" if r[idx] is None else str(r[idx]).replace("\n", " ").replace("|", "/").strip()
            col_label = str(raw_cols[idx])
            if idx in pii_indices:
                masked = _mask_single_pii_value(raw_val, col_label)
            elif sql_mentions_pii and re.fullmatch(r"0?[2689]\d{7,8}", re.sub(r"\D", "", raw_val)):
                masked = _mask_single_pii_value(raw_val, "phone")
            else:
                masked = _mask_pii_in_text_patterns(raw_val)
            cells_out.append(masked)
        md_lines.append("| " + " | ".join(cells_out) + " |")

    if has_more:
        md_lines.append(
            f"\n*(หมายเหตุความปลอดภัยข้อมูลส่วนบุคคล: จำกัดการแสดงข้อมูลรายแถวสูงสุด {max_rows} รายการสำหรับผู้ใช้งานทั่วไป)*"
        )
    return "\n".join(md_lines)


def _sanitize_query_output_for_general_user(raw_out: str, sql: str) -> str:
    """Fallback กรณีไม่ได้คิวรีตรงผ่าน SQLite"""
    if not raw_out or not raw_out.strip():
        return raw_out
    lines = raw_out.splitlines()
    is_agg = bool(_AGGREGATE_SQL_RE.search(sql or ""))
    max_data_rows = 50 if is_agg else 10
    cleaned = [_mask_pii_in_text_patterns(ln) for ln in lines[: max_data_rows + 4]]
    if len(lines) > max_data_rows + 4:
        cleaned.append(f"... (จำกัดการแสดงข้อมูลดิบสูงสุด {max_data_rows} รายการสำหรับผู้ใช้งานทั่วไป)")
    return "\n".join(cleaned)


def _load_configured_data_providers() -> dict[str, dict]:
    """ดึงรายการ API Data Providers ที่ Admin ตั้งค่าไว้ในระบบ (รวม datagoth มาตรฐาน + รายการที่เพิ่มเอง)"""
    providers: dict[str, dict] = {
        "datagoth": {
            "id": "datagoth",
            "name": "ศูนย์กลางข้อมูลเปิดภาครัฐ (Data.go.th CKAN Data API)",
            "url": (
                get_env("DATAGOTH_BASE_URL", "https://opend.data.go.th/get-ckan/datastore_search")
                or "https://opend.data.go.th/get-ckan/datastore_search"
            ).strip(),
            "api_key": (get_env("DATAGOTH_API_KEY", "") or "").strip(),
            "auth_header": "api-key",
            "resource_id": (get_env("DATAGOTH_RESOURCE_ID", "") or "").strip(),
        }
    }
    try:
        from db import get_extended_settings, list_api_connections
        for c in list_api_connections(category="data_api", include_secret=True):
            if c.get("id"):
                cid = str(c["id"]).strip().lower()
                providers[cid] = {
                    "id": cid,
                    "name": str(c.get("name") or cid),
                    "url": str(c.get("url") or "").strip(),
                    "api_key": str(c.get("api_key") or "").strip(),
                    "auth_header": str(c.get("auth_header") or "api-key").strip(),
                    "resource_id": str(c.get("resource_id") or "").strip(),
                }
        ext = get_extended_settings()
        for c in ext.get("custom_connections") or []:
            if c.get("category") == "data_api" and c.get("id"):
                cid = str(c["id"]).strip().lower()
                if cid not in providers:
                    providers[cid] = {
                        "id": cid,
                        "name": str(c.get("name") or cid),
                        "url": str(c.get("url") or "").strip(),
                        "api_key": str(c.get("api_key") or "").strip(),
                        "auth_header": str(c.get("auth_header") or "api-key").strip(),
                        "resource_id": str(c.get("resource_id") or "").strip(),
                    }
    except Exception:
        pass
    return providers


def _build_auth_headers(api_key: str, auth_header: str) -> dict[str, str]:
    headers = {"Accept": "application/json", "User-Agent": "AI-Agent-DataConnector/1.0"}
    if not api_key:
        return headers
    hdr = (auth_header or "api-key").strip()
    if hdr.lower() == "authorization" and not api_key.lower().startswith(("bearer ", "basic ")):
        headers["Authorization"] = f"Bearer {api_key}"
    else:
        headers[hdr] = api_key
    return headers


def _compact_json_records(data, max_rows: int = 25, max_chars: int = 7000) -> str:
    """ย่อผลลัพธ์ JSON ขนาดใหญ่ให้อ่านง่ายและไม่ล้น Context ของ LLM"""
    if isinstance(data, dict):
        # รูปแบบมาตรฐานของ CKAN datastore_search
        if isinstance(data.get("result"), dict) and isinstance(data["result"].get("records"), list):
            res = data["result"]
            records = res["records"][:max_rows]
            total = res.get("total", len(records))
            fields = [f.get("id") for f in (res.get("fields") or []) if f.get("id") and f.get("id") != "_id"]
            summary = {
                "total_records": total,
                "returned_rows": len(records),
                "fields": fields,
                "records": records,
            }
            text = json.dumps(summary, ensure_ascii=False, indent=2)
            return text[:max_chars] + ("\n... (ตัดข้อความบางส่วนเนื่องจากข้อมูลยาว)" if len(text) > max_chars else "")

        # รูปแบบ REST API ทั่วไปที่มีคีย์ data / items / results เป็น list
        for list_key in ("data", "items", "results", "rows", "records"):
            if isinstance(data.get(list_key), list):
                sliced = {**data, list_key: data[list_key][:max_rows], "_returned_count": len(data[list_key][:max_rows])}
                text = json.dumps(sliced, ensure_ascii=False, indent=2)
                return text[:max_chars] + ("\n... (ตัดข้อความบางส่วน)" if len(text) > max_chars else "")

    if isinstance(data, list):
        sliced = data[:max_rows]
        text = json.dumps({"returned_rows": len(sliced), "records": sliced}, ensure_ascii=False, indent=2)
        return text[:max_chars] + ("\n... (ตัดข้อความบางส่วน)" if len(text) > max_chars else "")

    text = json.dumps(data, ensure_ascii=False, indent=2) if not isinstance(data, str) else data
    return text[:max_chars]


def make_tools(retriever) -> list:
    """สร้างรายการ Tool พื้นฐาน"""

    @tool
    def get_current_time(timezone: str = "Asia/Bangkok") -> str:
        """ดูวันที่และเวลาปัจจุบัน ใช้ทุกครั้งที่ผู้ใช้ถามเรื่องวัน เวลา หรือวันที่
        timezone คือชื่อ IANA เช่น Asia/Bangkok, Asia/Tokyo, America/New_York"""
        try:
            return today_text(timezone)
        except ZoneInfoNotFoundError:
            return f"ไม่รู้จัก timezone: {timezone}"

    @tool
    def search_knowledge(query: str) -> str:
        """ค้นข้อมูลภายในบริษัทจากเอกสาร เช่น นโยบายการลา สวัสดิการ กฎระเบียบ
        query คือประโยคหรือคำค้นที่สื่อถึงสิ่งที่ต้องการรู้"""
        docs = retriever.invoke(query)
        if not docs:
            return "ไม่พบข้อมูลที่เกี่ยวข้องในเอกสาร"
        formatted = format_docs(docs)
        if is_privileged_table_access():
            return formatted
        return _mask_pii_in_text_patterns(formatted)

    @tool
    def calculate(expression: str) -> str:
        """คำนวณนิพจน์ทางคณิตศาสตร์ เช่น '15 * 8 + 3' หรือ '(1200 - 300) / 4'
        ใช้ทุกครั้งที่ต้องคำนวณตัวเลข ห้ามคำนวณในใจ"""
        try:
            return str(_eval(ast.parse(expression.strip(), mode="eval")))
        except ZeroDivisionError:
            return "คำนวณไม่ได้: หารด้วยศูนย์"
        except (ValueError, SyntaxError) as e:
            return f"คำนวณไม่ได้: {e}"

    @tool
    def web_search(query: str) -> str:
        """ค้นข้อมูลล่าสุดจากอินเทอร์เน็ต ใช้เมื่อคำถามเกี่ยวกับข่าว เหตุการณ์ปัจจุบัน
        วันสำคัญหรือวันหยุด (เช่น วันออกพรรษา) ราคา หรือข้อเท็จจริงที่เปลี่ยนตามเวลา
        query ควรเป็นคำค้นที่เจาะจง และใส่ปีที่ถูกต้องเสมอ เช่น 'วันออกพรรษา 2569'
        (ถ้าต้องใช้ปีปัจจุบันให้เรียก get_current_time ก่อน)"""
        return search_web(query)

    return [get_current_time, search_knowledge, calculate, web_search]


def make_table_tools(store) -> list:
    """Tool สำหรับข้อมูลตารางจาก Excel/CSV (SQL แบบอ่านอย่างเดียว + ป้องกัน PDPA และ Schema สำหรับ User ทั่วไป)"""

    @tool
    def list_tables() -> str:
        """ดูรายการตารางข้อมูลที่มาจากไฟล์ Excel/CSV ที่อัปโหลด พร้อมชื่อคอลัมน์ ชนิดข้อมูล และตัวอย่างแถว
        ต้องเรียกก่อน query_table ทุกครั้ง เพื่อใช้ชื่อตารางและคอลัมน์ที่ถูกต้อง"""
        raw = store.describe()
        if is_privileged_table_access():
            return raw
        return _mask_pii_in_text_patterns(raw)

    @tool
    def query_table(sql: str) -> str:
        """รันคำสั่ง SQLite แบบ SELECT เพื่อนับ รวมยอด หาค่าเฉลี่ย กรอง หรือจัดกลุ่มข้อมูลในตาราง
        ชื่อตารางและชื่อคอลัมน์ต้องครอบด้วย "..." เสมอ เช่น
        SELECT "แผนก", SUM("ยอดขาย") FROM "t_ab12cd34ef_1" GROUP BY "แผนก"
        ใช้ได้เฉพาะ SELECT ผลลัพธ์แสดงไม่เกิน 50 แถว"""
        clean_sql = (sql or "").strip()
        if re.search(r"\b(sqlite_master|sqlite_schema|sqlite_temp_master|pragma_)\b", clean_sql, re.I):
            return "ไม่อนุญาตให้คิวรีตารางโครงสร้างระบบภายในของฐานข้อมูล"

        privileged = is_privileged_table_access()
        if not privileged:
            if re.match(r"^\s*SELECT\s+\*\s+FROM\b", clean_sql, re.I) and not _AGGREGATE_SQL_RE.search(clean_sql):
                if not re.search(r"\bLIMIT\s+([1-9]|10)\b", clean_sql, re.I):
                    clean_sql = re.sub(r";\s*$", "", clean_sql)
                    if re.search(r"\bLIMIT\s+\d+", clean_sql, re.I):
                        clean_sql = re.sub(r"\bLIMIT\s+\d+", "LIMIT 10", clean_sql, flags=re.I)
                    else:
                        clean_sql = f"{clean_sql} LIMIT 10"

        if privileged:
            return store.query(clean_sql)
        direct_masked = _query_sqlite_directly_with_masking(store, clean_sql)
        if direct_masked is not None:
            return direct_masked
        raw_res = store.query(clean_sql)
        return _sanitize_query_output_for_general_user(raw_res, clean_sql)

    return [list_tables, query_table]


def make_data_api_tools() -> list:
    """Tool สำหรับเชื่อมต่อศูนย์กลางข้อมูลเปิดภาครัฐ (Data.go.th CKAN API) และ Custom REST Data API อื่นๆ"""

    @tool
    def list_data_apis() -> str:
        """ดูรายชื่อ API Data Providers ทั้งหมดที่ตั้งค่าไว้ในระบบ (เช่น Data.go.th หรือ REST API หน่วยงานอื่น)
        พร้อมรหัส provider_id, คำแนะนำเมื่อไหร่ควรเรียกใช้ และพารามิเตอร์ค้นหาที่รองรับ ควรเรียกก่อนใช้ query_data_api"""
        try:
            from smart_api_chat import list_all_smart_api_configs
            smart_cfgs = list_all_smart_api_configs()
        except Exception:
            smart_cfgs = {}

        provs = _load_configured_data_providers()
        lines = ["รายการ API Data Providers ที่พร้อมให้เรียกใช้:"]
        for pid, p in provs.items():
            sc = smart_cfgs.get(pid) or {}
            key_status = "ตั้งค่า API Key แล้ว" if p["api_key"] else "ยังไม่ได้ตั้ง API Key"
            method_lbl = sc.get("http_method") or "GET"
            res_note = f" | default resource_id: {p['resource_id']}" if p["resource_id"] else ""
            desc_note = f"\n    • เมื่อไหร่ควรใช้: {sc['tool_description']}" if sc.get("tool_description") else ""
            hint_note = f"\n    • พารามิเตอร์ที่รองรับ (ส่งใน params_json): {sc['param_hints']}" if sc.get("param_hints") else ""
            lines.append(
                f"- provider_id='{pid}' : {p['name']} [{method_lbl}] | URL: {p['url']} | Header: {p['auth_header']} ({key_status}){res_note}{desc_note}{hint_note}"
            )
        return "\n".join(lines)

    @tool
    def search_ckan_datasets(
        keyword: str,
        limit: int = 6,
        catalog_url: str = "https://data.go.th",
    ) -> str:
        """ค้นหารายชื่อชุดข้อมูลเปิดภาครัฐ (CKAN Catalog เช่น data.go.th) ด้วยคำสำคัญ (package_search)
        เพื่อหาชื่อชุดข้อมูล หน่วยงาน และรหัส resource_id สำหรับนำไปดึงข้อมูลจริงด้วย query_data_api ต่อไป
        keyword เช่น 'ประชากร', 'การท่องเที่ยว', 'พื้นที่ป่าไม้', 'งบประมาณ'"""
        base = (catalog_url or "https://data.go.th").strip().rstrip("/")
        try:
            _check_public_url(base)
        except ValueError as e:
            return f"URL ไม่ถูกต้องหรือไม่อนุญาต: {e}"

        provs = _load_configured_data_providers()
        dg_key = provs.get("datagoth", {}).get("api_key", "")
        headers = {"Accept": "application/json", "User-Agent": "AI-Agent-DataConnector/1.0"}
        if dg_key:
            headers["api-key"] = dg_key
            headers["Authorization"] = dg_key

        rows = max(1, min(int(limit or 6), 15))
        search_ep = f"{base}/api/3/action/package_search"
        try:
            resp = requests.get(search_ep, params={"q": keyword.strip(), "rows": rows}, headers=headers, timeout=20)
            resp.raise_for_status()
            payload = resp.json()
        except Exception as e:
            return f"ค้นหาชุดข้อมูลจาก {search_ep} ไม่สำเร็จ: {e}"

        result = payload.get("result") or {}
        datasets = result.get("results") or []
        total_count = result.get("count", len(datasets))
        if not datasets:
            return f"ไม่พบชุดข้อมูลใน {base} สำหรับคำค้น '{keyword}'"

        out = [f"[แหล่งที่มา: {base}] พบชุดข้อมูลสำหรับ '{keyword}' ทั้งหมด {total_count:,} ชุด (แสดง {len(datasets)} ชุดแรก):"]
        for idx, ds in enumerate(datasets, 1):
            title = ds.get("title") or ds.get("name") or "-"
            org = (ds.get("organization") or {}).get("title") or "-"
            ds_name = ds.get("name") or ds.get("id") or ""
            ds_url = f"{base}/dataset/{ds_name}" if ds_name else base
            notes = str(ds.get("notes") or "").strip().replace("\n", " ")[:160]
            out.append(f"\n{idx}. ชุดข้อมูล: {title}\n   หน่วยงาน: {org}\n   หน้าชุดข้อมูล: {ds_url}")
            if notes:
                out.append(f"   คำอธิบาย: {notes}")

            resources = ds.get("resources") or []
            if resources:
                out.append("   รายการทรัพยากร (Resources):")
                for r in resources[:5]:
                    rid = r.get("id") or ""
                    rfmt = (r.get("format") or "DATA").upper()
                    rname = r.get("name") or rfmt
                    rurl = r.get("url") or ""
                    ds_active = " [รองรับ Data API สด]" if r.get("datastore_active") else ""
                    out.append(f"   - resource_id='{rid}' ({rfmt}){ds_active} : {rname} | url={rurl}")
        return "\n".join(out)

    @tool
    def query_data_api(
        provider_id: str = "datagoth",
        resource_id: str = "",
        query: str = "",
        filters_json: str = "",
        endpoint_path: str = "",
        params_json: str = "",
        limit: int = 20,
    ) -> str:
        """ดึงข้อมูล JSON สดจาก API Data Provider ที่ตั้งค่าไว้ (รองรับทั้ง Data.go.th CKAN datastore_search และ Custom REST API)
        - provider_id: รหัสจาก list_data_apis เช่น 'datagoth' หรือ 'gw_xxxxxxxx'
        - resource_id: รหัสทรัพยากรชุดข้อมูล CKAN (เช่น '2ed9b52e-5cb9-4a81-bc72-865653b3c42d') หากไม่ระบุจะใช้ค่าเริ่มต้นของ provider
        - query: คำค้นหาในตารางข้อมูล CKAN (พารามิเตอร์ q=) เช่น 'ภูเก็ต' หรือ '2568'
        - filters_json: JSON object กรองค่าคอลัมน์แบบตรงตัวของ CKAN เช่น '{"จังหวัด": "กระบี่"}'
        - endpoint_path: (สำหรับ Custom REST API ทั่วไป) path ต่อท้าย Base URL เช่น '/v1/weather/today'
        - params_json: พารามิเตอร์ Query String เพิ่มเติมในรูป JSON object เช่น '{"year": "2025", "province": "Phuket"}'
        - limit: จำนวนแถวสูงสุดที่ดึง (1 - 100 ค่าเริ่มต้น 20)"""
        provs = _load_configured_data_providers()
        pid = (provider_id or "datagoth").strip().lower()
        if pid not in provs:
            return f"ไม่รู้จัก provider_id '{pid}' กรุณาเรียก list_data_apis() เพื่อตรวจสอบรหัสที่มีในระบบ"

        cfg = provs[pid]
        base_url = cfg["url"]
        if not base_url:
            return f"ผู้ให้บริการ '{cfg['name']}' ยังไม่ได้ตั้งค่า URL ในหน้า Connections"

        if ("data.go.th" in base_url.lower() or pid == "datagoth") and not cfg["api_key"]:
            return (
                "ยังไม่ได้ตั้งค่า API Key (User Token) ของ Data.go.th ในหน้า Settings -> Connections -> API Data Providers "
                "กรุณาใส่คีย์จาก https://opend.data.go.th ก่อนเรียกดึงตารางข้อมูล (แต่ยังสามารถค้นหารายชื่อชุดข้อมูลผ่าน search_ckan_datasets ได้)"
            )

        try:
            from smart_api_chat import (
                apply_smart_json_mapping,
                get_cached_api_response,
                get_smart_api_config,
                set_cached_api_response,
            )
            smart_cfg = get_smart_api_config(pid)
        except Exception:
            smart_cfg = {}
            apply_smart_json_mapping = None
            get_cached_api_response = lambda _k: None
            set_cached_api_response = lambda _k, _v, _t=180: None

        headers = _build_auth_headers(cfg["api_key"], cfg["auth_header"])
        for hk, hv in (smart_cfg.get("extra_headers") or {}).items():
            if hk and hv:
                headers[str(hk).strip()] = str(hv).strip()

        privileged = is_privileged_table_access()
        max_cap = 100 if privileged else 10
        safe_limit = max(1, min(int(limit or 20), max_cap))

        target_url = base_url.rstrip("/")
        if endpoint_path and endpoint_path.strip():
            ep = endpoint_path.strip()
            if ep.startswith(("http://", "https://")):
                return "ไม่อนุญาตให้ระบุ URL เต็มใน endpoint_path กรุณาระบุเฉพาะ path ต่อท้าย Base URL เช่น '/items'"
            target_url = f"{target_url}/{ep.lstrip('/')}"

        try:
            _check_public_url(target_url)
        except ValueError as e:
            return f"URL ไม่ถูกต้องหรือไม่อนุญาตตามนโยบายความปลอดภัย: {e}"

        params: dict = dict(smart_cfg.get("default_params") or {})
        if params_json and params_json.strip():
            try:
                extra_p = json.loads(params_json)
                if isinstance(extra_p, dict):
                    params.update(extra_p)
            except json.JSONDecodeError as e:
                return f"รูปแบบ params_json ไม่ใช่ JSON ที่ถูกต้อง: {e}"

        is_ckan = "datastore_search" in target_url.lower() or pid == "datagoth"
        eff_res_id = (resource_id or cfg["resource_id"] or "").strip()

        if is_ckan:
            if not eff_res_id and "resource_id=" not in target_url:
                return (
                    "กรุณาระบุ resource_id ของชุดข้อมูลที่ต้องการดึง "
                    "(สามารถค้นหา resource_id ได้โดยเรียก search_ckan_datasets ก่อน)"
                )
            if eff_res_id and "resource_id=" not in target_url:
                params["resource_id"] = eff_res_id
            params.setdefault("limit", safe_limit)
            if query and query.strip():
                params["q"] = query.strip()
            if filters_json and filters_json.strip():
                try:
                    parsed_f = json.loads(filters_json)
                    params["filters"] = json.dumps(parsed_f, ensure_ascii=False)
                except json.JSONDecodeError as e:
                    return f"รูปแบบ filters_json ไม่ถูกต้อง: {e}"
        else:
            if eff_res_id and "resource_id" not in params:
                params["resource_id"] = eff_res_id
            if query and query.strip() and "q" not in params:
                params["q"] = query.strip()

        http_method = str(smart_cfg.get("http_method") or "GET").upper()
        ttl_sec = int(smart_cfg.get("cache_ttl_sec", 180))
        cache_key = f"{pid}|{http_method}|{target_url}|{json.dumps(params, sort_keys=True, ensure_ascii=False)}"

        data = get_cached_api_response(cache_key) if ttl_sec > 0 else None
        if data is None:
            try:
                if http_method == "POST":
                    resp = requests.post(target_url, headers=headers, json=params or {}, timeout=25)
                else:
                    resp = requests.get(target_url, headers=headers, params=params or None, timeout=25)
                if resp.status_code in (401, 403):
                    return (
                        f"API ปฏิเสธการเข้าถึง (HTTP {resp.status_code}) จาก {cfg['name']} — "
                        f"กรุณาตรวจสอบ API Key และชื่อ Header ({cfg['auth_header']}) ในหน้า Connections"
                    )
                resp.raise_for_status()
            except requests.exceptions.RequestException as e:
                return f"เรียกใช้งาน {cfg['name']} ({target_url}) ไม่สำเร็จ: {e}"

            try:
                data = resp.json()
            except ValueError:
                raw_txt = resp.text.strip()[:4000]
                if not privileged:
                    raw_txt = _mask_pii_in_text_patterns(raw_txt)
                return f"[แหล่งที่มา: {cfg['name']} ({resp.url})]\n{raw_txt}"

            if isinstance(data, dict) and data.get("success") is False:
                return f"API ตอบกลับว่าไม่สำเร็จ: {json.dumps(data.get('error'), ensure_ascii=False)}"
            if ttl_sec > 0:
                set_cached_api_response(cache_key, data, ttl_sec)

        root_p = str(smart_cfg.get("json_root_path") or "").strip()
        sel_f = smart_cfg.get("selected_fields") or []
        if apply_smart_json_mapping is not None and (root_p or sel_f or not privileged):
            formatted = apply_smart_json_mapping(
                data,
                json_root_path=root_p,
                selected_fields=sel_f,
                max_rows=safe_limit,
                mask_pii=not privileged,
            )
        else:
            formatted = _compact_json_records(data, max_rows=safe_limit)
        return f"[แหล่งที่มา: {cfg['name']} ({target_url})]\n{formatted}"


    return [list_data_apis, search_ckan_datasets, query_data_api]
