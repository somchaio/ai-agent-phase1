"""tables.py - เก็บข้อมูลจาก Excel/CSV เป็นตาราง SQLite ให้ Agent ถามด้วย SQL แบบอ่านอย่างเดียว
แทนการ embedding ทุกแถว: นับ/รวม/เฉลี่ย/จัดกลุ่มได้ถูกต้อง และใช้พื้นที่น้อยกว่ามาก"""
import datetime as dt
import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

from providers import get_env

MAX_RESULT_ROWS = 50
MAX_CELL = 200
MAX_SQL_CHARS = 4000
QUERY_TIMEOUT = 5.0
NARRATIVE_MIN_AVG = 50      # คอลัมน์ข้อความที่ยาวเฉลี่ยตั้งแต่เท่านี้ ...
NARRATIVE_MIN_UNIQUE = 0.5  # ... และค่าส่วนใหญ่ไม่ซ้ำกัน = ข้อความบรรยาย (นำไป embed)
KEY_MAX_AVG = 40            # คอลัมน์ข้อความสั้น ใช้เป็นตัวระบุแถว (เช่น ชื่อ/รหัส)

# คอลัมน์ที่ยาวและไม่ซ้ำ แต่ค้นด้วย SQL LIKE ได้ดีกว่า จึงไม่นำไป embed
_DEFAULT_SKIP = "address,addr,ที่อยู่,email,e-mail,อีเมล,url,link,ลิงก์,website,เว็บไซต์"

def _skip_narrative(col: str) -> bool:
    words = get_env("NARRATIVE_SKIP_COLUMNS", _DEFAULT_SKIP) or ""
    name = col.lower()
    return any(w.strip().lower() and w.strip().lower() in name for w in words.split(","))

_NUM = re.compile(r"^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?$")
_LEADING_ZERO = re.compile(r"^[+-]?0\d")
# อนุญาตเฉพาะการอ่าน: SELECT, อ่านคอลัมน์, เรียกฟังก์ชัน (SUM, COUNT, strftime ...)
_ALLOWED = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}
META = """CREATE TABLE IF NOT EXISTS _tables (
    name TEXT PRIMARY KEY, doc_id TEXT NOT NULL, filename TEXT, sheet TEXT,
    columns TEXT NOT NULL, narrative TEXT NOT NULL, rows INTEGER NOT NULL, created_at REAL NOT NULL)"""

def _to_num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v) if v.is_integer() else v
    if isinstance(v, str):
        s = v.strip()
        # ขึ้นต้นด้วย 0 (เช่น 0812345678) = เบอร์โทร/รหัส ต้องเก็บเป็นข้อความ ไม่เช่นนั้นเลข 0 หาย
        if _NUM.match(s) and not _LEADING_ZERO.match(s):
            s = s.replace(",", "")
            return float(s) if "." in s else int(s)
    return None

def _as_text(v):
    if v is None:
        return None
    if isinstance(v, dt.datetime):  # วันที่เก็บเป็น YYYY-MM-DD ให้ใช้ strftime ใน SQL ได้
        return v.date().isoformat() if v.time() == dt.time(0) else v.isoformat(sep=" ", timespec="seconds")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip() or None

def _col_names(header: list) -> list:
    names, seen = [], set()
    for i, h in enumerate(header):
        n = re.sub(r"\s+", "_", str(h).strip()).replace('"', "")[:60] or f"col{i + 1}"
        if n.lower() == "_row":
            n = "_row_"
        base, k = n, 2
        while n.lower() in seen:  # ชื่อคอลัมน์ใน SQLite ไม่สนตัวพิมพ์เล็ก/ใหญ่
            n, k = f"{base}_{k}", k + 1
        seen.add(n.lower())
        names.append(n)
    return names

def _text_stats(values) -> tuple[int, float, float]:
    vals = [v for v in values if isinstance(v, str) and v]
    if not vals:
        return 0, 0.0, 0.0
    return len(vals), sum(map(len, vals)) / len(vals), len(set(vals)) / len(vals)


def _fmt(v, limit: int = MAX_CELL) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        v = round(v, 4)
    s = str(v).replace("\n", " ").replace("|", "/")
    return s if len(s) <= limit else s[:limit] + "…"


class TableStore:
    def __init__(self):
        self.path = get_env("TABLES_DB", "./data/tables.sqlite")
        self._lock = threading.Lock()

    def _connect(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(META)
        return conn

    def _readonly(self):
        uri = Path(self.path).resolve().as_uri() + "?mode=ro"
        return sqlite3.connect(uri, uri=True, timeout=30)

    # ---------- นำเข้า ----------
    def create(self, doc_id: str, index: int, filename: str, sheet: str, header: list, rows: list) -> dict:
        names = _col_names(header)
        n = len(names)
        data = [list(r) for r in rows]
        types = []
        for j in range(n):  # เดาชนิด: ทุกค่าที่ไม่ว่างเป็นตัวเลข = คอลัมน์ตัวเลข
            raw = [r[j] for r in data]
            nums = [_to_num(v) for v in raw]
            if any(v is not None for v in raw) and all(x is not None for v, x in zip(raw, nums) if v is not None):
                types.append("INTEGER" if all(isinstance(x, int) for x in nums if x is not None) else "REAL")
                for r, x in zip(data, nums):
                    r[j] = x
            else:
                types.append("TEXT")
                for r in data:
                    r[j] = _as_text(r[j])
        narrative, key = [], None
        for j in range(n):
            if types[j] != "TEXT":
                continue
            count, avg, uniq = _text_stats(r[j] for r in data)
            if (count and avg >= NARRATIVE_MIN_AVG and uniq >= NARRATIVE_MIN_UNIQUE
                    and not _skip_narrative(names[j])):
                narrative.append(j)
            elif key is None and count and avg <= KEY_MAX_AVG:
                key = j
        name = f"t_{doc_id[:10]}_{index}"
        coldefs = ", ".join(f'"{c}" {t}' for c, t in zip(names, types))  # ชื่อคอลัมน์ตัด " ออกแล้ว
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    conn.execute(f'DROP TABLE IF EXISTS "{name}"')
                    conn.execute(f'CREATE TABLE "{name}" ("_row" INTEGER PRIMARY KEY, {coldefs})')
                    marks = ", ".join(["?"] * (n + 1))
                    conn.executemany(f'INSERT INTO "{name}" VALUES ({marks})',
                                     ([i, *r] for i, r in enumerate(data, 1)))
                    conn.execute("INSERT OR REPLACE INTO _tables VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (
                        name, doc_id, filename, sheet,
                        json.dumps(list(zip(names, types)), ensure_ascii=False),
                        json.dumps([names[j] for j in narrative], ensure_ascii=False),
                        len(data), time.time()))
            finally:
                conn.close()
        return {"name": name, "columns": names, "types": types,
                "narrative": narrative, "key": key, "rows": data}

    # ---------- ให้ Agent ใช้ ----------
    def describe(self, max_chars: int = 8000) -> str:
        empty = "ยังไม่มีตารางข้อมูล (ยังไม่มีการอัปโหลดไฟล์ Excel/CSV)"
        if not os.path.exists(self.path):
            return empty
        parts = []
        try:
            conn = self._readonly()
            try:
                metas = conn.execute("SELECT name, filename, sheet, columns, narrative, rows "
                                     "FROM _tables ORDER BY created_at").fetchall()
                for name, filename, sheet, cols, narr, nrows in metas:
                    cols, narr = json.loads(cols), set(json.loads(narr))
                    coltxt = ", ".join(f'"{c}" {t}' + (" [ข้อความบรรยาย]" if c in narr else "")
                                       for c, t in cols)
                    sample = conn.execute(f'SELECT * FROM "{name}" LIMIT 3').fetchall()
                    lines = [f'ตาราง "{name}" จาก {filename}' + (f" ({sheet})" if sheet else "") + f" {nrows} แถว",
                             f'คอลัมน์: "_row" INTEGER (เลขแถว), {coltxt}', "ตัวอย่าง:"]
                    lines += ["  " + " | ".join(_fmt(v, 60) for v in r) for r in sample]
                    parts.append("\n".join(lines))
            finally:
                conn.close()
        except sqlite3.Error:
            return empty
        text = "\n\n".join(parts) or empty
        return text if len(text) <= max_chars else text[:max_chars] + "\n...(ตัดท้าย มีตารางมากเกินแสดง)"

    def query(self, sql: str) -> str:
        sql = (sql or "").strip().rstrip(";").strip()
        if not sql:
            return "SQL error: ไม่มีคำสั่ง"
        if len(sql) > MAX_SQL_CHARS:
            return "SQL error: คำสั่งยาวเกินไป"
        if not os.path.exists(self.path):
            return "ยังไม่มีตารางข้อมูล"
        conn = self._readonly()  # ชั้นที่ 1: เปิดแบบอ่านอย่างเดียว
        deadline = time.monotonic() + QUERY_TIMEOUT
        conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10000)  # ชั้นที่ 2: จำกัดเวลา
        conn.set_authorizer(lambda action, *args: sqlite3.SQLITE_OK if action in _ALLOWED
                            else sqlite3.SQLITE_DENY)  # ชั้นที่ 3: อนุญาตเฉพาะการอ่าน
        try:
            cur = conn.execute(sql)  # execute รับได้คำสั่งเดียว ต่อ ; คำสั่งที่สองไม่ได้
            rows = cur.fetchmany(MAX_RESULT_ROWS + 1)  # ชั้นที่ 4: จำกัดจำนวนแถว
            cols = [d[0] for d in (cur.description or [])]
        except (sqlite3.Error, sqlite3.Warning) as e:
            return (f"SQL error: {e} (ตรวจชื่อตาราง/คอลัมน์ด้วย list_tables "
                    'และครอบชื่อด้วย "..." ใช้ได้เฉพาะ SELECT)')
        finally:
            conn.close()
        if not rows:
            return "ผลลัพธ์: ไม่มีแถวที่ตรงเงื่อนไข"
        shown = rows[:MAX_RESULT_ROWS]
        lines = ["| " + " | ".join(cols) + " |"]
        lines += ["| " + " | ".join(_fmt(v) for v in r) + " |" for r in shown]
        if len(rows) > MAX_RESULT_ROWS:
            lines.append(f"(แสดง {MAX_RESULT_ROWS} แถวแรก ถ้าต้องการสรุป ให้ใช้ COUNT/SUM/GROUP BY)")
        return "\n".join(lines)

    # ---------- จัดการ ----------
    def names_for(self, doc_id: str) -> list[str]:
        if not os.path.exists(self.path):
            return []
        conn = self._connect()
        try:
            return [r[0] for r in conn.execute("SELECT name FROM _tables WHERE doc_id = ?", (doc_id,))]
        finally:
            conn.close()

    def drop_doc(self, doc_id: str) -> None:
        if not os.path.exists(self.path):
            return
        with self._lock:
            conn = self._connect()
            try:
                with conn:
                    for (name,) in conn.execute("SELECT name FROM _tables WHERE doc_id = ?", (doc_id,)).fetchall():
                        conn.execute(f'DROP TABLE IF EXISTS "{name}"')  # name สร้างโดยโค้ดเราเอง
                    conn.execute("DELETE FROM _tables WHERE doc_id = ?", (doc_id,))
                conn.execute("VACUUM")  # คืนพื้นที่ดิสก์
            finally:
                conn.close()

    def reset(self) -> None:
        for suffix in ("", "-wal", "-shm"):
            try:
                os.remove(self.path + suffix)
            except FileNotFoundError:
                pass

    def list_tables_meta(self) -> list[dict]:
        """คืนรายการตารางทั้งหมดพร้อมรายชื่อคอลัมน์และคอลัมน์บรรยายที่เลือกไว้ (สำหรับหน้าตั้งค่า Admin)"""
        if not os.path.exists(self.path):
            return []
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT name, doc_id, filename, sheet, columns, narrative, rows, created_at "
                "FROM _tables ORDER BY created_at DESC"
            ).fetchall()
            out = []
            for name, doc_id, filename, sheet, cols_json, narr_json, nrows, created_at in rows:
                cols = json.loads(cols_json)
                narr = json.loads(narr_json)
                out.append({
                    "name": name,
                    "doc_id": doc_id,
                    "filename": filename or "",
                    "sheet": sheet or "",
                    "columns": [{"name": c, "type": t} for c, t in cols],
                    "narrative": narr,
                    "rows": nrows,
                    "created_at": created_at,
                })
            return out
        finally:
            conn.close()

    def set_narrative_columns(self, table_name: str, narrative_cols: list[str]) -> dict:
        """อัปเดตรายชื่อคอลัมน์บรรยายของตาราง และดึงข้อมูลแถวเพื่อนำไปสร้างเวกเตอร์ใหม่"""
        if not os.path.exists(self.path):
            raise ValueError("ไม่พบฐานข้อมูลตาราง")
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT doc_id, filename, sheet, columns FROM _tables WHERE name = ?",
                    (table_name,),
                ).fetchone()
                if not row:
                    raise ValueError(f"ไม่พบตาราง {table_name}")
                doc_id, filename, sheet, cols_json = row
                cols = json.loads(cols_json)
                col_names = [c for c, _ in cols]
                col_types = [t for _, t in cols]
                valid_narr = [c for c in narrative_cols if c in col_names]

                conn.execute(
                    "UPDATE _tables SET narrative = ? WHERE name = ?",
                    (json.dumps(valid_narr, ensure_ascii=False), table_name),
                )
                conn.commit()

                # ดึงข้อมูลทั้งหมดในตารางเพื่อนำไปคำนวณเวกเตอร์ใหม่
                col_expr = ", ".join(f'"{c}"' for c in col_names)
                data_rows = conn.execute(f'SELECT {col_expr} FROM "{table_name}" ORDER BY "_row"').fetchall()
            finally:
                conn.close()

        # หาคอลัมน์ key สั้น ๆ ตัวแรกที่ไม่ใช่ narrative
        key_idx = None
        for j, (c, t) in enumerate(cols):
            if t == "TEXT" and c not in valid_narr:
                key_idx = j
                break
        narr_indices = [col_names.index(c) for c in valid_narr]
        return {
            "name": table_name,
            "doc_id": doc_id,
            "filename": filename or "",
            "sheet": sheet or "",
            "columns": col_names,
            "types": col_types,
            "narrative": narr_indices,
            "key": key_idx,
            "rows": [list(r) for r in data_rows],
        }
