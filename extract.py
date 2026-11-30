"""extract.py - ดึงข้อความและตารางจากไฟล์ที่อัปโหลด พร้อม OCR สำหรับหน้า PDF สแกนและรูปภาพ
(รองรับ OpenThai 2.1 OCR Text + เชื่อมบริบทหัวข้อ/สังกัดข้ามหน้ากระดาษอัตโนมัติ + จัดตารางบน CPU)"""
import csv
import inspect
import io
import logging
import os
import re
import sys
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from providers import env_bool, get_env

log = logging.getLogger("agent-api")

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
ALLOWED = (".txt", ".md", ".markdown", ".pdf", ".docx", ".pptx", ".html", ".htm", ".xlsx", ".csv", *IMAGE_EXTS)
OLD_OFFICE = (".doc", ".xls", ".ppt")

MIN_TEXT_CHARS = 20            # หน้า PDF ที่ดึงข้อความตรง ๆ ได้น้อยกว่านี้ ถือว่าเป็นภาพสแกน
OCR_DPI = 200
MAX_UNZIPPED = 200 * 1024 * 1024
_THAI_GAP = re.compile(r"(?<=[\u0E00-\u0E7F])[ \t]+(?=[\u0E00-\u0E7F])")

OPENTHAI_REPO_ID = "iapp/OpenThai2.1-OCR-Text-20261118"
DEFAULT_OPENTHAI_DIR = "./data/models/OpenThai2.1-OCR-Text"

_OPENTHAI_LOCK = threading.Lock()
_OPENTHAI_ENGINE = None
_OPENTHAI_LOADED_KEY = ""

# ตรวจจับฟอนต์ PDF ภาษาไทยที่รหัสสระอา ('า') กลายเป็นสระอำ ('ำ') ทั้งบรรทัด (มักเกิดกับหัวข้อตัวหนา)
_BROKEN_FONT_DETECTOR = re.compile(
    r"(?:กำร|งำน|ขำย|ลูกค้ำ|บริหำร|สำนัก|มำตร|ฐำน|สำร|สถำ|พัฒนำ|ตำม|ด้ำน|หมำย|ควำม|ภำค|สำขำ|กลำง|สุรำษ|ธำนี|ธรรมรำช|พำณิชย์|พัทยำ|เกำะ|เทคโนโลยีสำร|วำงแผน|กระบวนกำร|บัญชีกำร|ทรัพยำกร|สอบทำน|นำย|นำง|ประชำ)"
)
_TRUE_SARA_AM_WORDS = re.compile(
    r"(สำนัก|สำรอง|สำเร็จ|สำคัญ|สำรวจ|สำหรับ|กำกับ|กำหนด|กำลัง|กำไร|ดำเนิน|ดำรง|ตำบล|ตำแหน่ง|ตำรวจ|อำเภอ|อำนาจ|อำนวย|ลำดับ|ลำปาง|ลำพูน|คำสั่ง|คำนวณ|คำขอ|ประจำ|นำเข้า|แนะนำ|ชำระ|ทำเนียบ|ดำเกิง|จำเริญ|ลำยง|สำราญ|สำเริง|คำรณ|คำนึง|สำลี|อำพัน|อำพล|ดำรงค์)"
)

# ตรวจจับหัวข้อหน่วยงาน/สังกัด/หมวดหมู่ เพื่อส่งต่อบริบทข้ามหน้ากระดาษและข้าม Chunk
_SECTION_HEADING_RE = re.compile(
    r"^(?:ส่วน|ฝ่าย|สำนัก|สำนักงาน|กอง|กลุ่ม|กลุ่มงาน|ศูนย์|ภาค|เขต|สาขา|แผนก|สายงาน|หมวด|ด้าน|จังหวัด|พื้นที่)\S+",
)
_IGNORE_HEADING_WORDS = {
    "สังกัด", "ลำดับ", "ชื่อ - นามสกุล", "ชื่อ-นามสกุล", "ตำแหน่ง", "รหัสพนักงาน", "หมายเหตุ",
}

# คำนำหน้าชื่อบุคคลทุกประเภท (ป้องกันไม่ให้ชนกับชื่อตำแหน่ง เช่น นายช่าง, นายทะเบียน, นายสถานี, นางพยาบาล)
_PERSON_PREFIX_PAT = (
    r"(?:นาย(?!ช่าง|ทะเบียน|สถานี|ตรวจ|ท่า)|นางสาว|นาง(?!พยาบาล)|น\.?\s*ส\.?"
    r"|ว่าที่\s*[ก-ฮ.]+(?:\s*หญิง)?|ร\.?\s*[ตทอ]\.(?:\s*หญิง)?|ร\.?\s*[ตทอ](?=\s+หญิง)"
    r"|พ\.?\s*[ตทอจ]\.(?:\s*หญิง)?|จ\.?\s*ส\.?\s*[ตทอ]\.?|จ\.?\s*[ตทอ]\.?"
    r"|ส\.?\s*[ตทอ]\.?|น\.?\s*[ตทอ]\.(?:\s*หญิง)?|ม\.?\s*ร\.?\s*ว\.?|ม\.?\s*ล\.?|ดร\.?)"
)
_TITLE_PREFIX_RE = re.compile(r"^" + _PERSON_PREFIX_PAT + r"\s*[ก-ฮ]")
_ITEM_START_RE = re.compile(r"^(\d{1,4})\s*(" + _PERSON_PREFIX_PAT + r"[^\n]+)$")


class ExtractError(Exception):
    """ข้อผิดพลาดที่ผู้ใช้แก้ได้เอง ข้อความจึงแสดงให้ผู้ใช้เห็นได้"""


@dataclass
class Extracted:
    sections: list = field(default_factory=list)     # [(ตำแหน่ง เช่น "หน้า 3", ข้อความ)]
    pages: int = 0
    ocr_pages: int = 0
    ocr_engine: str = ""
    extract_ms: int = 0
    auto_tables: list = field(default_factory=list)  # [(label, header, rows)] สำหรับนำเข้า SQLite อัตโนมัติ


def _int(name: str, default: int) -> int:
    try:
        return int(float(get_env(name, str(default)) or default))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(get_env(name, str(default)) or default)
    except ValueError:
        return default


def _fix_broken_thai_font(text: str) -> str:
    """ซ่อมฟอนต์ PDF ภาษาไทยทั้ง 2 อาการ:
    1) สระอำแท้ถูกแยกเป็น 'พยัญชนะ + ช่องว่าง + า/ำ' (เช่น 'นายด าเกิง' -> 'นายดำเกิง', 'รับช ำระเงิน' -> 'รับชำระเงิน', 'นางล ายง' -> 'นางลำยง')
    2) ฟอนต์ตัวหนาที่รหัสสระอา ('า') เพี้ยนเป็นสระอำ ('ำ') ทั้งบรรทัด (เช่น 'ส่วนวำงแผนและสนับสนุนกำรตรวจสอบ' -> 'ส่วนวางแผนและสนับสนุนการตรวจสอบ')"""
    if not text:
        return text
    out_lines = []
    for ln in text.splitlines():
        s = re.sub(r"([\u0E01-\u0E2E][\u0E48-\u0E4B]?)[ \t]+[าำ](?=[\u0E01-\u0E4E])", "\\1\u0001", ln)
        s = re.sub(r"(?<!\S)นำงสำว", "นางสาว", s)
        s = re.sub(r"(?<!\S)นำย(?!อำเภอ)", "นาย", s)
        s = re.sub(r"(?<!\S)นำง", "นาง", s)
        if "\u0e33" in s and _BROKEN_FONT_DETECTOR.search(s):
            s = _TRUE_SARA_AM_WORDS.sub(lambda m: m.group(0).replace("ำ", "\u0001"), s)
            s = s.replace("\u0e33", "า")
        s = re.sub(r"([\u0E48-\u0E4B])\u0E33(?=[\u0E01-\u0E2E])", "\\1า", s)
        s = s.replace("\u0001", "ำ")
        out_lines.append(s)
    return "\n".join(out_lines)


def _is_section_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 120 or s in _IGNORE_HEADING_WORDS:
        return False
    if s.startswith(("หน้าที่ ", "บัญชีรายละเอียด", "|", "[")):
        return False
    if re.match(r"^\d+", s):
        return False
    return bool(_SECTION_HEADING_RE.match(s))


def _extract_emp_id_and_pos(line: str, pos_already_has_level: bool = False) -> tuple[str, str | None]:
    """แยก (ข้อความตำแหน่ง/ระดับ, รหัสพนักงาน 6-10 หลัก) ออกจากบรรทัดเดียวกันอย่างแม่นยำ:
    - รองรับทั้งรหัส 8 หลักมาตรฐาน, รหัส 7 หลักที่พิมพ์ตก, รหัสที่มีช่องว่างคั่นกลาง
    - รองรับกรณีเลขระดับตำแหน่ง (1-10) ไหลมาติดหน้ารหัสพนักงานโดยเช็กก่อนว่าชื่อตำแหน่งมีเลขระดับอยู่แล้วหรือยัง"""
    s = line.strip()
    if re.match(r"^[\d\s]{6,12}$", s):
        d_str = re.sub(r"\s+", "", s)
        if 6 <= len(d_str) <= 11 and d_str.isdigit():
            if not pos_already_has_level:
                if len(d_str) == 10 and d_str[:2] == "10" and d_str[2] in "01":
                    return "10", d_str[2:]
                if len(d_str) == 9 and d_str[0] in "123456789" and d_str[1] in "01":
                    return d_str[0], d_str[1:]
                if len(d_str) == 8 and d_str[0] in "456789" and d_str[1] in "01":
                    return d_str[0], d_str[1:]
            if len(d_str) == 10 and d_str[:2] == "10" and d_str[2] in "01":
                return ("10" if not pos_already_has_level else ""), d_str[2:]
            if len(d_str) == 9 and d_str[0] in "123456789" and d_str[1] in "01":
                return (d_str[0] if not pos_already_has_level else ""), d_str[1:]
            return "", d_str

    m_tail = re.search(r"^(.*?)\s+(\d{6,10})$", s)
    if m_tail:
        head, tail_d = m_tail.group(1).strip(), m_tail.group(2)
        head_has_lvl = bool(re.search(r"(?:^|\s)(1[0-2]|[1-9])\s*$", head))
        if not head_has_lvl:
            if len(tail_d) == 10 and tail_d[:2] == "10" and tail_d[2] in "01":
                return f"{head} 10".strip(), tail_d[2:]
            if len(tail_d) == 9 and tail_d[0] in "123456789" and tail_d[1] in "01":
                return f"{head} {tail_d[0]}".strip(), tail_d[1:]
        return head, tail_d

    m_tail9 = re.search(r"^(.*?\D)(10|[1-9])([01]\d{6,7})$", s)
    if m_tail9:
        return f"{m_tail9.group(1).strip()} {m_tail9.group(2)}".strip(), m_tail9.group(3)

    return s, None

_LAB_DATE_RE = re.compile(
    r"(?:Collection\s*Date|Check\s*in\s*Date|Report\s*Date|วันที่ตรวจ|วันที่)\s*[:.]?\s*(\d{1,2}[/\-]\d{1,2}[/\-]\d{2,4})",
    re.I,
)
_LAB_HN_RE = re.compile(r"\bHN\.?\s*[:.]?\s*([A-Za-z0-9\-/]+)", re.I)


def _extract_lab_tables_from_sections(sections: list[tuple[str, str]]) -> list:
    """สกัดตารางผลตรวจ Lab (TEST | RESULT | UNIT | REFERENCE RANGE) จากหน้าสแกน OCR เป็นตาราง SQL อัตโนมัติ
    โดยยังคงเนื้อหาใบปะหน้าสรุปความเห็นแพทย์ไว้ใน Vector/FTS Chunks ตามปกติ"""
    lab_rows = []
    last_date = ""
    last_hn = ""
    for loc, text in sections:
        m_pg = re.search(r"(\d+)", loc or "")
        page_num = int(m_pg.group(1)) if m_pg else 1
        m_dt = _LAB_DATE_RE.search(text)
        if m_dt:
            last_date = m_dt.group(1).strip()
        m_hn = _LAB_HN_RE.search(text)
        if m_hn:
            last_hn = m_hn.group(1).strip()

        for raw_ln in text.splitlines():
            s = raw_ln.strip()
            if "|" not in s or set(s) <= {"|", "-", " ", ":"}:
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) < 2:
                continue
            test_name = cells[0].lstrip('*"- ').strip()
            res_val = cells[1].strip()
            unit_val = cells[2].strip() if len(cells) > 2 else ""
            ref_val = cells[3].strip() if len(cells) > 3 else ""
            if not test_name or test_name.upper() in ("TEST", "TESTS", "ITEM", "รายการตรวจ"):
                continue
            if any(k in test_name.lower() for k in ("หมายเลขทะเบียน", "gender", "ward", "phuket", "tel.", "hn.", "age :")):
                continue
            num_m = re.match(r"^[<>~]?\s*(-?\d+(?:\.\d+)?)$", res_val.replace(",", ""))
            is_qual = bool(re.match(r"^(?:Negative|Positive|Normal|Abnormal|Trace|Non-reactive|Reactive|[1-4]\+)$", res_val, re.I))
            if not (num_m or is_qual):
                continue
            lab_rows.append([
                last_date,
                last_hn,
                test_name,
                res_val,
                float(num_m.group(1)) if num_m else None,
                unit_val,
                ref_val,
                page_num,
            ])

    if len(lab_rows) >= 4:
        header = ["วันที่ตรวจ", "HN", "รายการตรวจ_TEST", "ผลตรวจ_RESULT", "ค่าตัวเลข", "หน่วย_UNIT", "ค่าอ้างอิง_REF", "หน้า"]
        return [("ตารางผลตรวจห้องปฏิบัติการ_Lab", header, lab_rows)]
    return []

def _stitch_cross_page_sections(sections: list[tuple[str, str]]) -> tuple[list[tuple[str, str]], list]:
    """เชื่อมบริบทหัวข้อสังกัดข้ามหน้ากระดาษ + สกัดทุกแถวรายชื่อเป็นตาราง SQL (auto_tables) ครบ 100%"""
    if not sections:
        return sections, []

    fixed_sections = [(loc, _fix_broken_thai_font(raw_text)) for loc, raw_text in sections]

    records: list[dict] = []
    section_members: dict[str, list[str]] = {}
    section_order: list[str] = []
    active_sec = "ไม่ระบุสังกัด"
    cur_rec: dict | None = None
    pending_seq: int | None = None

    def flush_cur():
        nonlocal cur_rec
        if not cur_rec:
            return
        pos_str = re.sub(r"\s+", " ", " ".join(cur_rec["pos_parts"])).strip()
        # ระดับตำแหน่งที่แท้จริงต้องเป็นเลข 1-12 ที่อยู่ท้ายชื่อตำแหน่ง (ป้องกันไม่ให้เอาเลขลำดับหรือรหัสพนักงานมาเป็นระดับ)
        m_lvl = re.search(r"(?:^|\s|(?<=[\u0E00-\u0E7F]))(1[0-2]|[1-9])\s*$", pos_str)
        lvl = m_lvl.group(1) if m_lvl else ""
        base_pos = re.sub(r"\s*(?:1[0-2]|[1-9])\s*$", "", pos_str).strip() or pos_str
        emp_id = cur_rec["emp_id"] or ""
        prefix = emp_id[0] if emp_id else ""
        grp = "N1" if prefix == "0" else ("N2" if prefix == "1" else ("อื่นๆ" if prefix else ""))
        rec = {
            "seq": int(cur_rec["seq"]),
            "name": cur_rec["name"],
            "department": cur_rec["department"],
            "position_full": pos_str,
            "position_name": base_pos,
            "level": lvl,
            "emp_id": emp_id,
            "emp_prefix": prefix,
            "emp_group": grp,
            "page": cur_rec["page"],
        }
        records.append(rec)
        sec_key = rec["department"]
        if sec_key not in section_members:
            section_members[sec_key] = []
            section_order.append(sec_key)
        section_members[sec_key].append(f"{rec['seq']} {rec['name']}")
        cur_rec = None

    for loc, text in fixed_sections:
        m_pg = re.search(r"(\d+)", loc or "")
        page_num = int(m_pg.group(1)) if m_pg else 1
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        i = 0
        while i < len(lines):
            s = lines[i]
            if s.startswith(("หน้าที่ ", "บัญชีรายละเอียด", "[")) or s in _IGNORE_HEADING_WORDS:
                i += 1
                continue
            if _is_section_heading(s):
                flush_cur()
                pending_seq = None
                active_sec = re.sub(r"\s+", " ", s)
                if active_sec not in section_members:
                    section_members[active_sec] = []
                    section_order.append(active_sec)
                i += 1
                continue

            # กรณีบรรทัดนี้เป็นตัวเลข 1-4 หลักเดี่ยวๆ
            if re.match(r"^\d{1,4}$", s):
                num_val = int(s)
                last_seq = int(cur_rec["seq"]) if cur_rec else (records[-1]["seq"] if records else 0)
                if (i + 1) < len(lines) and _TITLE_PREFIX_RE.match(lines[i + 1]):
                    s = f"{s} {lines[i + 1]}"
                    i += 1
                elif num_val in (last_seq + 1, last_seq + 2):
                    if cur_rec and not cur_rec["pos_parts"] and int(cur_rec["seq"]) == num_val:
                        i += 1
                        continue
                    pending_seq = num_val
                    i += 1
                    continue
                elif cur_rec is not None and 1 <= num_val <= 12 and not re.search(r"(?:^|\s)(1[0-2]|[1-9])\s*$", " ".join(cur_rec["pos_parts"])):
                    cur_rec["pos_parts"].append(s)
                    i += 1
                    continue
                else:
                    i += 1
                    continue

            m_item = _ITEM_START_RE.match(s)
            if not m_item and (records or active_sec != "ไม่ระบุสังกัด"):
                # กรณีคำนำหน้าชื่อพิเศษนอกเหนือรายการมาตรฐาน (เช่น ยศทหาร/ตำรวจ/วิชาการ) แต่มีเลขลำดับต่อเนื่องจากคนก่อนหน้า
                m_seq_any = re.match(r"^(\d{1,4})\s*([ก-ฮ][^\n]{3,90})$", s)
                if m_seq_any:
                    cand_no = int(m_seq_any.group(1))
                    cand_txt = m_seq_any.group(2).strip()
                    last_seq = int(cur_rec["seq"]) if cur_rec else (records[-1]["seq"] if records else 0)
                    is_date_or_unit = bool(re.match(r"^(?:มกราคม|กุมภาพันธ์|มีนาคม|เมษายน|พฤษภาคม|มิถุนายน|กรกฎาคม|สิงหาคม|กันยายน|ตุลาคม|พฤศจิกายน|ธันวาคม|ราย|คน|ข้อ|หมวด|หน้า|ปี)", cand_txt))
                    if not is_date_or_unit and (1 <= cand_no - last_seq <= 5 or (last_seq == 0 and cand_no == 1)):
                        m_item = m_seq_any
            if m_item:
                flush_cur()
                seq_str, rest_name = m_item.group(1), m_item.group(2).strip()
                pending_seq = None
                name_part, inline_emp = _extract_emp_id_and_pos(rest_name, False)
                cur_rec = {
                    "seq": seq_str,
                    "name": name_part,
                    "department": active_sec,
                    "pos_parts": [],
                    "emp_id": inline_emp,
                    "page": page_num,
                }
                if inline_emp:
                    flush_cur()
                i += 1
                continue

            # กรณีบรรทัดนี้เป็นชื่อคนที่มีคำนำหน้าชื่อชัดเจน แต่เลขลำดับแยกไปอยู่บรรทัดก่อนหน้า/ถัดไป
            if pending_seq is not None and _TITLE_PREFIX_RE.match(s):
                flush_cur()
                last_seq = records[-1]["seq"] if records else 0
                use_seq = pending_seq if pending_seq is not None else (last_seq + 1)
                pending_seq = None
                name_part, inline_emp = _extract_emp_id_and_pos(s, False)
                cur_rec = {
                    "seq": str(use_seq),
                    "name": name_part,
                    "department": active_sec,
                    "pos_parts": [],
                    "emp_id": inline_emp,
                    "page": page_num,
                }
                if inline_emp:
                    flush_cur()
                i += 1
                continue

            if cur_rec is not None:
                cur_pos_str = " ".join(cur_rec["pos_parts"])
                has_lvl = bool(re.search(r"(?:^|\s)(1[0-2]|[1-9])\s*$", cur_pos_str))
                pos_part, emp_id = _extract_emp_id_and_pos(s, has_lvl)
                if pos_part and len(pos_part) <= 90:
                    cur_rec["pos_parts"].append(pos_part)
                if emp_id:
                    cur_rec["emp_id"] = emp_id
                    flush_cur()
            i += 1
    flush_cur()

    # กรองแถวปลอมที่อาจติดมาจากชื่อผู้ลงนามท้ายประกาศ (ไม่มีรหัสพนักงาน หรือเลขลำดับซ้ำกับแถวที่มีรหัสพนักงานครบแล้ว)
    if len(records) >= 5:
        emp_populated_ratio = sum(1 for r in records if r["emp_id"]) / len(records)
        if emp_populated_ratio >= 0.85:
            valid_seqs_with_emp = {r["seq"] for r in records if r["emp_id"]}
            cleaned_records = []
            for r in records:
                if not r["emp_id"] and (r["seq"] in valid_seqs_with_emp or r["seq"] > max(valid_seqs_with_emp, default=0)):
                    # เอาออกจากรายชื่อสังกัดด้วยเพื่อไม่ให้ยอดสังกัดเกินจริง
                    sec_list = section_members.get(r["department"]) or []
                    tag_item = f"{r['seq']} {r['name']}"
                    if tag_item in sec_list:
                        sec_list.remove(tag_item)
                    continue
                cleaned_records.append(r)
            records = cleaned_records

    active_sec = ""
    stitched_sections: list[tuple[str, str]] = []
    injected_summary_for: set[str] = set()
    rec_by_seq = {r["seq"]: r for r in records}

    for loc, text in fixed_sections:
        lines = text.splitlines()
        new_lines: list[str] = []
        page_started_with_carry = False

        for ln in lines:
            s = ln.strip()
            if not s:
                new_lines.append(ln)
                continue
            if _is_section_heading(s):
                active_sec = re.sub(r"\s+", " ", s)
                members = section_members.get(active_sec) or []
                new_lines.append(active_sec)
                if members and active_sec not in injected_summary_for:
                    injected_summary_for.add(active_sec)
                    first_no = members[0].split()[0]
                    last_no = members[-1].split()[0]
                    names_str = ", ".join(members[:25]) + (" ..." if len(members) > 25 else "")
                    new_lines.append(
                        f"[สรุปสังกัด {active_sec}: มีผู้เข้าร่วมทั้งหมด {len(members)} คน (ลำดับที่ {first_no} ถึง {last_no}) ได้แก่ {names_str}]"
                    )
                continue

            m_item = _ITEM_START_RE.match(s)
            if m_item and active_sec:
                seq_num = int(m_item.group(1))
                r_info = rec_by_seq.get(seq_num)
                if not page_started_with_carry and active_sec not in "\n".join(new_lines):
                    page_started_with_carry = True
                    members = section_members.get(active_sec) or []
                    new_lines.append(
                        f"[หัวข้อ/สังกัดต่อเนื่องจากหน้าก่อน: {active_sec} (รวมทั้งสังกัด {len(members)} คน)]"
                    )
                extra_tags = [f"สังกัด: {active_sec}"]
                if r_info and r_info.get("emp_id"):
                    extra_tags.append(f"รหัส: {r_info['emp_id']} ({r_info['emp_group']})")
                new_lines.append(f"{s} [{' | '.join(extra_tags)}]")
            else:
                new_lines.append(ln)

        stitched_sections.append((loc, "\n".join(new_lines)))

    auto_tables = []
    if len(records) >= 5:
        header = [
            "ลำดับ",
            "ชื่อ_นามสกุล",
            "สังกัด",
            "ตำแหน่ง",
            "ตำแหน่งหลัก",
            "ระดับ",
            "รหัสพนักงาน",
            "รหัสขึ้นต้น",
            "กลุ่มพนักงาน",
            "หน้า",
        ]
        rows = [
            [
                r["seq"],
                r["name"],
                r["department"],
                r["position_full"],
                r["position_name"],
                r["level"],
                r["emp_id"],
                r["emp_prefix"],
                r["emp_group"],
                r["page"],
            ]
            for r in records
        ]
        auto_tables.append(("ตารางรายชื่อในเอกสาร", header, rows))

        total_recs = len(records)
        c0 = sum(1 for r in records if r["emp_prefix"] == "0")
        c1 = sum(1 for r in records if r["emp_prefix"] == "1")
        c_other = sum(1 for r in records if r["emp_prefix"] not in ("0", "1"))
        p0 = round(c0 * 100.0 / total_recs, 2) if total_recs else 0.0
        p1 = round(c1 * 100.0 / total_recs, 2) if total_recs else 0.0
        p_other = round(c_other * 100.0 / total_recs, 2) if total_recs else 0.0

        from collections import Counter
        lvl_counts = Counter(r["level"] for r in records if r["level"])
        pos_counts = Counter(r["position_name"] for r in records if r["position_name"])
        other_prefixes = sorted({r["emp_prefix"] for r in records if r["emp_prefix"] not in ("0", "1", "")})
        other_lbl = f"รหัสขึ้นต้นด้วย {', '.join(repr(x) for x in other_prefixes)}" if other_prefixes else "อื่นๆ"

        other_str = f" | กลุ่มอื่นๆ ({other_lbl}) จำนวน {c_other} คน ({p_other}%)" if c_other > 0 else ""
        summary_lines = [
            "[สรุปสถิติภาพรวมของเอกสารทั้งฉบับ (คำนวณจากทุกรายการครบ 100%)]",
            f"- จำนวนผู้เข้าร่วมโครงการทั้งหมด: {total_recs} คน (ลำดับที่ {records[0]['seq']} ถึง {records[-1]['seq']})",
            f"- สัดส่วนตามรหัสพนักงาน: กลุ่ม N1 (รหัสขึ้นต้นด้วย '0') จำนวน {c0} คน ({p0}%) | กลุ่ม N2 (รหัสขึ้นต้นด้วย '1') จำนวน {c1} คน ({p1}%){other_str} | รวมทั้งหมด {total_recs} คน (100%)",
        ]
        if lvl_counts:
            lvl_str = ", ".join(f"ระดับ {k}: {v} คน" for k, v in sorted(lvl_counts.items(), key=lambda x: int(x[0]) if x[0].isdigit() else 99))
            summary_lines.append(f"- สรุปจำนวนแยกตามระดับ: {lvl_str}")
        if pos_counts:
            top_pos = ", ".join(f"{k} ({v} คน)" for k, v in pos_counts.most_common(15))
            summary_lines.append(f"- สรุปจำนวนแยกตามตำแหน่งหลัก: {top_pos}")
        summary_lines.append(f"- จำนวนหน่วยงาน/สังกัดที่มีผู้เข้าร่วม: {len([s for s in section_order if section_members.get(s)])} สังกัด (ข้อมูลทั้ง {total_recs} แถวถูกนำเข้าตาราง SQL แล้ว สามารถใช้ query_table คิวรีนับด้วยเงื่อนไขคอลัมน์ได้ทุกเงื่อนไข)")

        first_loc, first_txt = stitched_sections[0]
        stitched_sections[0] = (first_loc, "\n".join(summary_lines) + "\n\n" + first_txt)
        if not auto_tables:
            auto_tables = _extract_lab_tables_from_sections(fixed_sections)
        return stitched_sections, auto_tables

    return stitched_sections, auto_tables

def sniff(ext: str, head: bytes) -> None:
    """ตรวจว่าเนื้อไฟล์ตรงกับนามสกุล (กันไฟล์อื่นสวมนามสกุล)"""
    ext = ext.lower()
    if ext == ".pdf":
        ok = b"%PDF" in head[:1024]
    elif ext in (".docx", ".xlsx", ".pptx"):
        ok = head.startswith(b"PK")
    elif ext == ".png":
        ok = head.startswith(b"\x89PNG\r\n\x1a\n")
    elif ext in (".jpg", ".jpeg"):
        ok = head.startswith(b"\xff\xd8\xff")
    elif ext == ".webp":
        ok = len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    else:
        ok = b"\x00" not in head
    if not ok:
        raise ExtractError("เนื้อหาไฟล์ไม่ตรงกับนามสกุลไฟล์")


def _decode(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp874"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _check_zip(path: str) -> None:
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if len(infos) > 5000 or sum(i.file_size for i in infos) > MAX_UNZIPPED:
                raise ExtractError("ไฟล์ถูกบีบอัดผิดปกติ (ขยายแล้วใหญ่เกินกำหนด)")
    except zipfile.BadZipFile:
        raise ExtractError("ไฟล์เสียหายหรือไม่ใช่ไฟล์ Office ที่ถูกต้อง")


def _rows_to_markdown_table(raw_rows: list) -> str:
    """แปลงรายการแถวตาราง (2D list) เป็นตาราง Markdown มาตรฐาน
    (ข้ามตารางที่ไม่มีเส้นคั่นแถวแนวนอนซึ่งทำให้หลายสิบบรรทัดถูกยุบรวมในช่องเดียว)"""
    cleaned_rows = []
    for r in raw_rows:
        if not r:
            continue
        # ป้องกันกรณีตารางใน PDF ไม่มีเส้นคั่นแถวแนวนอน จน PyMuPDF ยุบรวมรายชื่อทั้งหน้าไว้ในเซลล์เดียว
        if any(str(c or "").count("\n") >= 4 for c in r):
            return ""
        cells = [re.sub(r"\s+", " ", str(c or "")).replace("|", " ").strip() for c in r]
        if any(cells):
            cleaned_rows.append(cells)
    if len(cleaned_rows) < 2:
        return ""
    width = max(len(r) for r in cleaned_rows)
    if width < 2 or width > 24:
        return ""
    non_empty_cols = [
        col_i for col_i in range(width)
        if any(col_i < len(r) and r[col_i] for r in cleaned_rows)
    ]
    if len(non_empty_cols) < 2:
        return ""
    norm_rows = [
        [r[col_i] if col_i < len(r) else "" for col_i in non_empty_cols]
        for r in cleaned_rows
    ]
    col_count = len(non_empty_cols)
    header = [h if h else f"คอลัมน์ {i + 1}" for i, h in enumerate(norm_rows[0])]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(["---"] * col_count) + " |",
    ]
    for r in norm_rows[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def _extract_plain(path: str) -> Extracted:
    with open(path, "rb") as f:
        text = _fix_broken_thai_font(_decode(f.read()))
    return Extracted([("", text)] if text.strip() else [])


def _rows_to_lines(rows, label: str, budget: list) -> list:
    header, lines = None, []
    prefix = f"[{label}] " if label else ""
    for row in rows:
        cells = ["" if v is None else str(v).strip() for v in row]
        if not any(cells):
            continue
        if header is None:
            header = [c or f"คอลัมน์{i + 1}" for i, c in enumerate(cells)]
            continue
        budget[0] -= 1
        if budget[0] < 0:
            raise ExtractError("จำนวนแถวมากเกินกำหนด กรุณาแบ่งไฟล์")
        pairs = []
        for i, c in enumerate(cells):
            if c:
                name = header[i] if i < len(header) else f"คอลัมน์{i + 1}"
                pairs.append(f"{name}: {c}")
        lines.append(prefix + "; ".join(pairs))
    if header and not lines:
        lines.append(prefix + " | ".join(header))
    return lines


def _extract_csv(path: str) -> Extracted:
    with open(path, "rb") as f:
        text = _decode(f.read())
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    lines = _rows_to_lines(csv.reader(io.StringIO(text), dialect), "", [_int("MAX_SHEET_ROWS", 20000)])
    return Extracted([("", "\n".join(lines))] if lines else [])


def _extract_xlsx(path: str) -> Extracted:
    _check_zip(path)
    from openpyxl import load_workbook
    budget = [_int("MAX_SHEET_ROWS", 20000)]
    wb = load_workbook(path, read_only=True, data_only=True)
    sections = []
    try:
        for ws in wb.worksheets:
            lines = _rows_to_lines(ws.iter_rows(values_only=True), ws.title, budget)
            if lines:
                sections.append((f"ชีต {ws.title}", "\n".join(lines)))
    finally:
        wb.close()
    return Extracted(sections, pages=len(sections))


def _extract_docx(path: str) -> Extracted:
    _check_zip(path)
    from docx import Document
    doc = Document(path)
    lines = []
    for block in doc.iter_inner_content():
        if hasattr(block, "rows"):
            raw_tbl = []
            for row in block.rows:
                cells = []
                for cell in row.cells:
                    t = cell.text.strip()
                    if not cells or cells[-1] != t:
                        cells.append(t)
                if any(cells):
                    raw_tbl.append(cells)
            md_tbl = _rows_to_markdown_table(raw_tbl)
            if md_tbl:
                lines.append(md_tbl)
            else:
                for r in raw_tbl:
                    lines.append(" | ".join(c for c in r if c))
        else:
            t = block.text.strip()
            if t:
                lines.append(t)
    full_txt = _fix_broken_thai_font("\n".join(lines))
    if not full_txt.strip():
        return Extracted([])
    stitched, auto_tbls = _stitch_cross_page_sections([("", full_txt)])
    return Extracted(stitched, pages=1, auto_tables=auto_tbls)


def _ocr_vision_png(png_bytes: bytes) -> str:
    """ส่งภาพหน้า PDF ให้ Vision LLM (เช่น ict-vllm/typhoon-ocr-1-5) ถอดข้อความและจัดโครงสร้างตารางเป็น Markdown"""
    import base64
    from providers import _post_json

    api_key = get_env("MATCHA_API_KEY", required=True)
    base_url = (get_env("MATCHA_BASE_URL", "https://aigateway.ntictsolution.com/v1") or "").rstrip("/")
    model = get_env("OCR_VISION_MODEL", "ict-vllm/typhoon-ocr-1-5") or "ict-vllm/typhoon-ocr-1-5"
    timeout = _int("OCR_PAGE_TIMEOUT", 60)
    verify = env_bool("MATCHA_VERIFY_SSL", True)

    b64 = base64.b64encode(png_bytes).decode("ascii")
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "ถอดข้อความภาษาไทยและตัวเลขทั้งหมดจากภาพเอกสารนี้อย่างแม่นยำตามต้นฉบับ\n"
                            "กติกาสำคัญสำหรับตารางข้อมูล:\n"
                            "1. หากพบตารางตัวเลขหรือรายการบัญชี ให้จัดโครงสร้างเป็น Markdown Table (| หัวตาราง | ...) เสมอ "
                            "เพื่อให้ตัวเลขตรงกับหัวคอลัมน์และแถวที่ถูกต้อง\n"
                            "2. หากมีหัวตารางซ้อนหลายชั้น ให้ยุบรวมเป็นหัวตารางแถวเดียวที่ชัดเจน เช่น '| รายการ | มค.-มิย.65 มูลค่า | มค.-มิย.65 % | ...'\n"
                            "3. ตัวเลขในวงเล็บทางบัญชี เช่น (60.75) หรือติดลบ ให้คงไว้อย่างถูกต้อง\n"
                            "4. ตอบเฉพาะเนื้อหาเอกสารที่ถอดได้เท่านั้น ไม่ต้องใส่คำอธิบายเพิ่มเติม"
                        ),
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/png;base64,{b64}"},
                    },
                ],
            }
        ],
        "temperature": 0.0,
        "max_tokens": 4096,
    }
    try:
        data = _post_json(f"{base_url}/chat/completions", api_key, payload, timeout, verify)
        text = data["choices"][0]["message"].get("content") or ""
        return text.strip()
    except Exception as e:
        raise ExtractError(f"Vision OCR ({model}) ไม่สำเร็จ: {e}") from e


def _resolve_openthai_dir() -> Path:
    configured = get_env("OPENTHAI_OCR_DIR", "")
    if configured:
        return Path(configured).resolve()
    v21 = Path(DEFAULT_OPENTHAI_DIR).resolve()
    if (v21 / "runtime" / "line_engine.py").is_file():
        return v21
    v20 = Path("./data/models/OpenThai2.0-OCR-Text").resolve()
    if (v20 / "runtime" / "line_engine.py").is_file():
        return v20
    return v21


def _get_openthai_ocr():
    global _OPENTHAI_ENGINE, _OPENTHAI_LOADED_KEY
    model_dir = _resolve_openthai_dir()
    threads = max(1, _int("OPENTHAI_OCR_THREADS", 2))
    use_rec2 = env_bool("OPENTHAI_OCR_USE_REC2", True)
    cache_key = f"{model_dir}|{threads}|{use_rec2}"

    with _OPENTHAI_LOCK:
        if _OPENTHAI_ENGINE is not None and _OPENTHAI_LOADED_KEY == cache_key:
            return _OPENTHAI_ENGINE

        if not (model_dir / "runtime" / "line_engine.py").is_file():
            if env_bool("OPENTHAI_OCR_AUTO_DOWNLOAD", True):
                try:
                    from huggingface_hub import snapshot_download
                    os.makedirs(model_dir, exist_ok=True)
                    snapshot_download(repo_id=OPENTHAI_REPO_ID, local_dir=str(model_dir))
                except Exception as e:
                    raise ExtractError(
                        f"ไม่พบโมเดล OpenThai 2.1 OCR ที่ {model_dir} และดาวน์โหลดอัตโนมัติไม่สำเร็จ: {e}"
                    ) from e
            else:
                raise ExtractError(
                    f"ไม่พบโมเดล OpenThai 2.1 OCR ใน {model_dir} "
                    f"(รัน: hf download {OPENTHAI_REPO_ID} --local-dir {DEFAULT_OPENTHAI_DIR})"
                )

        try:
            if str(model_dir) not in sys.path:
                sys.path.insert(0, str(model_dir))
            from runtime.line_engine import LineOCR

            sig = inspect.signature(LineOCR.__init__)
            init_kwargs = {"threads": threads}
            if "use_rec2" in sig.parameters:
                init_kwargs["use_rec2"] = use_rec2
            elif "dual_rec" in sig.parameters:
                init_kwargs["dual_rec"] = use_rec2

            _OPENTHAI_ENGINE = LineOCR(str(model_dir), **init_kwargs)
            _OPENTHAI_LOADED_KEY = cache_key
            return _OPENTHAI_ENGINE
        except ImportError as e:
            raise ExtractError(
                f"ขาดแพ็กเกจสำหรับ OpenThai OCR ({e}) กรุณารัน: pip install onnxruntime opencv-python-headless pyclipper"
            ) from e
        except Exception as e:
            raise ExtractError(f"โหลดโมเดล OpenThai 2.1 OCR Text ไม่สำเร็จ: {e}") from e


def _parse_box_bounds(ln: dict) -> tuple[float, float, float, float] | None:
    box = ln.get("box") or ln.get("bbox") or ln.get("polygon") or ln.get("points")
    if isinstance(box, (list, tuple)) and len(box) > 0:
        if isinstance(box[0], (list, tuple)) and len(box[0]) >= 2:
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            return min(xs), min(ys), max(xs), max(ys)
        if len(box) == 4 and all(isinstance(v, (int, float)) for v in box):
            x1, y1, v3, v4 = [float(v) for v in box]
            if v3 > x1 and v4 > y1:
                return x1, y1, v3, v4
            return x1, y1, x1 + max(1.0, v3), y1 + max(1.0, v4)
        if len(box) >= 8 and all(isinstance(v, (int, float)) for v in box):
            xs = [float(box[i]) for i in range(0, len(box), 2)]
            ys = [float(box[i]) for i in range(1, len(box), 2)]
            return min(xs), min(ys), max(xs), max(ys)
    if all(k in ln for k in ("x", "y", "w", "h")):
        x, y, w, h = float(ln["x"]), float(ln["y"]), float(ln["w"]), float(ln["h"])
        return x, y, x + w, y + h
    return None


def _reconstruct_layout_from_ocr_lines(lines: list, min_conf: float = 0.75) -> str:
    items = []
    plain_fallback = []
    for ln in lines:
        if not isinstance(ln, dict):
            continue
        conf = float(ln.get("confidence", ln.get("score", 1.0)))
        txt = str(ln.get("text") or "").strip()
        if not txt or (min_conf > 0 and conf < min_conf):
            continue
        plain_fallback.append(txt)
        bounds = _parse_box_bounds(ln)
        if bounds:
            x1, y1, x2, y2 = bounds
            h = max(8.0, y2 - y1)
            cy = (y1 + y2) / 2.0
            items.append({"text": txt, "x1": x1, "x2": x2, "y1": y1, "y2": y2, "cy": cy, "h": h})

    if len(items) < 2 or len(items) < len(plain_fallback) * 0.5:
        return "\n".join(plain_fallback).strip()

    items.sort(key=lambda b: (b["cy"], b["x1"]))
    rows: list[list[dict]] = []
    for it in items:
        if not rows:
            rows.append([it])
            continue
        last_row = rows[-1]
        avg_cy = sum(x["cy"] for x in last_row) / len(last_row)
        avg_h = sum(x["h"] for x in last_row) / len(last_row)
        tol = max(avg_h, it["h"]) * 0.55
        if abs(it["cy"] - avg_cy) <= tol:
            last_row.append(it)
        else:
            rows.append([it])

    structured_rows: list[list[str]] = []
    for r in rows:
        r.sort(key=lambda b: b["x1"])
        cells: list[str] = []
        prev_x2 = None
        prev_h = 16.0
        for cell in r:
            clean_cell = cell["text"].replace("|", " ").strip()
            if prev_x2 is not None and (cell["x1"] - prev_x2) < (prev_h * 0.85):
                cells[-1] = f"{cells[-1]} {clean_cell}".strip()
            else:
                cells.append(clean_cell)
            prev_x2 = max(prev_x2 or 0.0, cell["x2"])
            prev_h = cell["h"]
        structured_rows.append(cells)

    out_lines: list[str] = []
    i = 0
    while i < len(structured_rows):
        row = structured_rows[i]
        if len(row) >= 2:
            tbl_block = [row]
            j = i + 1
            while j < len(structured_rows) and len(structured_rows[j]) >= 2:
                tbl_block.append(structured_rows[j])
                j += 1
            if len(tbl_block) >= 2:
                max_cols = min(12, max(len(r) for r in tbl_block))
                for r_idx, tr in enumerate(tbl_block):
                    padded = (tr + [""] * max_cols)[:max_cols]
                    out_lines.append("| " + " | ".join(padded) + " |")
                    if r_idx == 0:
                        out_lines.append("| " + " | ".join(["---"] * max_cols) + " |")
                i = j
                continue
            out_lines.append(" | ".join(row))
        else:
            out_lines.append(row[0])
        i += 1

    return "\n".join(out_lines).strip()


def _ocr_openthai_png(png_bytes: bytes) -> str:
    from PIL import Image
    ocr = _get_openthai_ocr()
    min_conf = _float("OPENTHAI_MIN_CONFIDENCE", 0.75)
    det_limit = _int("OPENTHAI_DET_LIMIT", 1280)
    use_xy_table = env_bool("OPENTHAI_XY_TABLE_LAYOUT", True)

    with Image.open(io.BytesIO(png_bytes)) as img:
        rgb = img.convert("RGB")
        read_sig = inspect.signature(ocr.read)
        read_kwargs = {}
        if "det_limit" in read_sig.parameters:
            read_kwargs["det_limit"] = det_limit
        elif "max_side_len" in read_sig.parameters:
            read_kwargs["max_side_len"] = det_limit
        if "min_confidence" in read_sig.parameters:
            read_kwargs["min_confidence"] = min_conf
        elif "drop_score" in read_sig.parameters:
            read_kwargs["drop_score"] = min_conf

        result = ocr.read(rgb, **read_kwargs)

    if not isinstance(result, dict):
        return str(result).strip()

    lines = result.get("lines")
    if isinstance(lines, list) and lines and use_xy_table:
        reconstructed = _reconstruct_layout_from_ocr_lines(lines, min_conf=min_conf)
        if reconstructed:
            return reconstructed

    return (result.get("text") or "").strip()


def _ocr_png_bytes(png_bytes: bytes) -> str:
    ocr_mode = (get_env("OCR_PROVIDER", "tesseract") or "tesseract").lower()
    if ocr_mode == "vision":
        return _ocr_vision_png(png_bytes)
    if ocr_mode == "openthai":
        return _ocr_openthai_png(png_bytes)

    import pytesseract
    from PIL import Image
    with Image.open(io.BytesIO(png_bytes)) as img:
        try:
            text = pytesseract.image_to_string(
                img, lang=get_env("OCR_LANG", "tha+eng") or "tha+eng",
                timeout=_int("OCR_PAGE_TIMEOUT", 60))
        except pytesseract.TesseractNotFoundError:
            raise ExtractError("ไม่พบโปรแกรม Tesseract บนเซิร์ฟเวอร์ จึง OCR ไม่ได้")
        except RuntimeError:
            raise ExtractError("OCR ไม่สำเร็จ (ใช้เวลานานเกินกำหนด หรือชุดภาษาไม่ครบ)")
    return _THAI_GAP.sub("", text).strip()


def _current_ocr_engine_label() -> str:
    ocr_mode = (get_env("OCR_PROVIDER", "tesseract") or "tesseract").lower()
    if ocr_mode == "vision":
        return get_env("OCR_VISION_MODEL", "ict-vllm/typhoon-ocr-1-5") or "ict-vllm/typhoon-ocr-1-5"
    if ocr_mode == "openthai":
        model_dir = _resolve_openthai_dir()
        has_v21 = (
            "2.1" in model_dir.name
            or (model_dir / "rec2.onnx").is_file()
            or (model_dir / "models" / "rec2.onnx").is_file()
        )
        return "openthai-2.1-ocr" if has_v21 else "openthai-2.0-ocr"
    return "tesseract"


def _ocr_page(page) -> str:
    pix = page.get_pixmap(dpi=OCR_DPI)
    return _ocr_png_bytes(pix.tobytes("png"))


def _extract_digital_pdf_page_text(page) -> str:
    """ดึงข้อความจากหน้า PDF ดิจิทัล พร้อมตรวจจับเฉพาะตารางที่มีเส้นแบ่งแถวจริง (ข้ามตารางที่ยุบรวมทั้งหน้าเป็นเซลล์เดียว)"""
    base_text = _fix_broken_thai_font(page.get_text().strip())
    if len(base_text) < MIN_TEXT_CHARS or not hasattr(page, "find_tables"):
        return base_text
    try:
        finder = page.find_tables()
        tables = getattr(finder, "tables", None) or []
        md_tables = []
        for tab in tables:
            raw_rows = tab.extract()
            md = _rows_to_markdown_table(raw_rows)
            if md:
                md_tables.append(_fix_broken_thai_font(md))
        if md_tables:
            return base_text + "\n\n[ตารางในหน้านี้]\n" + "\n\n".join(md_tables)
    except Exception:
        pass
    return base_text


def _extract_image(path: str, on_progress: Callable | None = None) -> Extracted:
    from PIL import Image
    if on_progress:
        on_progress("ocr", 0, 1, "กำลังอ่านภาพด้วย OCR (1/1)...")
    t0 = time.perf_counter()
    buf = io.BytesIO()
    with Image.open(path) as img:
        img.convert("RGB").save(buf, format="PNG")
    text = _fix_broken_thai_font(_ocr_png_bytes(buf.getvalue()))
    ms = int((time.perf_counter() - t0) * 1000)
    if on_progress:
        on_progress("ocr", 1, 1, "อ่านภาพด้วย OCR เสร็จสิ้น (1/1)")
    sections = [("ภาพ 1", text)] if text else []
    return Extracted(
        sections,
        pages=1,
        ocr_pages=1,
        ocr_engine=_current_ocr_engine_label(),
        extract_ms=ms,
    )


def _extract_pdf(path: str, on_progress: Callable | None = None) -> Extracted:
    import pymupdf
    max_pages, max_ocr = _int("MAX_PDF_PAGES", 300), _int("MAX_OCR_PAGES", 100)
    t0 = time.perf_counter()
    doc = pymupdf.open(path)
    try:
        if getattr(doc, "needs_pass", False):
            raise ExtractError("PDF นี้มีรหัสผ่าน ไม่รองรับ")
        n = len(doc)
        if n > max_pages:
            raise ExtractError(f"PDF มี {n} หน้า เกินกำหนด {max_pages} หน้า")

        if on_progress:
            on_progress("scan", 0, n, f"กำลังตรวจสอบหน้า PDF (0/{n} หน้า)...")

        texts, need_ocr = [], []
        for i in range(n):
            t = _extract_digital_pdf_page_text(doc[i])
            texts.append(t)
            if len(t) < MIN_TEXT_CHARS:
                need_ocr.append(i)

        if len(need_ocr) > max_ocr:
            raise ExtractError(f"PDF มี {len(need_ocr)} หน้าที่ต้อง OCR เกินกำหนด {max_ocr} หน้า "
                               "กรุณาแบ่งไฟล์แล้วอัปโหลดใหม่")

        total_ocr = len(need_ocr)
        engine_label = _current_ocr_engine_label() if total_ocr else "pdf-text"
        for idx, page_idx in enumerate(need_ocr, start=1):
            if on_progress:
                on_progress(
                    "ocr",
                    idx - 1,
                    total_ocr,
                    f"กำลังอ่าน OCR หน้า {page_idx + 1}/{n} ({idx}/{total_ocr})",
                )
            t = _ocr_page(doc[page_idx])
            if t:
                texts[page_idx] = _fix_broken_thai_font(t)
            if on_progress:
                on_progress(
                    "ocr",
                    idx,
                    total_ocr,
                    f"อ่าน OCR แล้ว {idx}/{total_ocr} หน้า (หน้า {page_idx + 1}/{n})",
                )
    finally:
        doc.close()

    ms = int((time.perf_counter() - t0) * 1000)
    raw_sections = [(f"หน้า {i + 1}", t) for i, t in enumerate(texts) if t]
    stitched_sections, auto_tbls = _stitch_cross_page_sections(raw_sections)
    return Extracted(
        stitched_sections,
        pages=n,
        ocr_pages=len(need_ocr),
        ocr_engine=engine_label,
        extract_ms=ms,
        auto_tables=auto_tbls,
    )


def _iter_pptx_shapes(shapes):
    """วนอ่านทุก Shape ในสไลด์ รวมถึง Shape ที่ถูกจัดกลุ่มซ้อนอยู่ข้างใน (GroupShape)"""
    for shp in shapes:
        if getattr(shp, "shape_type", None) == 6 or hasattr(shp, "shapes"):  # MSO_SHAPE_TYPE.GROUP == 6
            yield from _iter_pptx_shapes(shp.shapes)
        else:
            yield shp


def _extract_pptx(path: str, on_progress: Callable | None = None) -> Extracted:
    _check_zip(path)
    from pptx import Presentation

    prs = Presentation(path)
    total_slides = len(prs.slides)
    max_slides = _int("MAX_PDF_PAGES", 300)
    if total_slides > max_slides:
        raise ExtractError(f"ไฟล์นำเสนอมี {total_slides} สไลด์ เกินกำหนด {max_slides} สไลด์")

    sections: list[tuple[str, str]] = []
    auto_tables: list = []
    budget = [_int("MAX_SHEET_ROWS", 100000)]

    for idx, slide in enumerate(prs.slides, start=1):
        if on_progress:
            on_progress("scan", idx - 1, total_slides, f"กำลังอ่านสไลด์ที่ {idx}/{total_slides}...")

        slide_lines: list[str] = []
        title_text = ""
        if getattr(slide.shapes, "title", None) and slide.shapes.title.has_text_frame:
            title_text = slide.shapes.title.text_frame.text.strip()
            if title_text:
                slide_lines.append(f"# {title_text}")

        tbl_seq = 0
        for shp in _iter_pptx_shapes(slide.shapes):
            if getattr(shp, "has_table", False):
                raw_tbl = []
                for row in shp.table.rows:
                    cells = []
                    for cell in row.cells:
                        c_txt = re.sub(r"\s+", " ", (cell.text or "")).strip()
                        # ป้องกันเซลล์ที่ถูก Merge ซ้ำติดกันในแนวนอน
                        if not cells or cells[-1] != c_txt or c_txt == "":
                            cells.append(c_txt)
                    if any(cells):
                        raw_tbl.append(cells)

                md_tbl = _rows_to_markdown_table(raw_tbl)
                if md_tbl:
                    slide_lines.append(md_tbl)
                elif raw_tbl:
                    for r in raw_tbl:
                        slide_lines.append(" | ".join(c for c in r if c))

                if len(raw_tbl) >= 3:
                    parsed_tbl = _table_from_rows(raw_tbl, budget)
                    if parsed_tbl:
                        tbl_seq += 1
                        lbl = f"สไลด์ที่ {idx}" + (f" ตาราง {tbl_seq}" if tbl_seq > 1 else "")
                        auto_tables.append((lbl, *parsed_tbl))

            elif getattr(shp, "has_text_frame", False):
                if getattr(slide.shapes, "title", None) is not None and shp == slide.shapes.title:
                    continue
                paras = [p.text.strip() for p in shp.text_frame.paragraphs if p.text and p.text.strip()]
                if paras:
                    slide_lines.append("\n".join(paras))

        # ดึงบันทึกผู้บรรยาย (Speaker Notes)
        if getattr(slide, "has_notes_slide", False) and slide.notes_slide and slide.notes_slide.notes_text_frame:
            notes_txt = slide.notes_slide.notes_text_frame.text.strip()
            if notes_txt:
                slide_lines.append(f"[บันทึกผู้บรรยาย]\n{notes_txt}")

        cleaned = _fix_broken_thai_font("\n\n".join(slide_lines).strip())
        if cleaned:
            sections.append((f"สไลด์ที่ {idx}", cleaned))

    if on_progress and total_slides:
        on_progress("scan", total_slides, total_slides, f"อ่านครบ {total_slides} สไลด์แล้ว")

    return Extracted(sections=sections, pages=total_slides, auto_tables=auto_tables)


_HTML_NOISE_TAGS = (
    "script", "style", "noscript", "svg", "canvas", "iframe",
    "nav", "footer", "header", "aside", "form", "button", "dialog",
)
_HTML_NOISE_ATTR_RE = re.compile(
    r"(?:^|[\s_-])(nav|navbar|menu|sidebar|side-bar|footer|cookie|popup|modal|breadcrumb|pagination|share|social|login|banner-ad)(?:$|[\s_-])",
    re.I,
)


def extract_clean_html_content(raw_html: str) -> tuple[str, str, list]:
    """สกัด (title, clean_markdown_text, auto_tables) จาก HTML ดิบ
    โดยตัดแท็กส่วนเกินออกและรักษาโครงสร้างหัวข้อ + ตารางข้อมูล (ใช้ร่วมกับ Deep Crawler รอบที่ 2 ได้ทันที)"""
    from bs4 import BeautifulSoup, Comment

    soup = BeautifulSoup(raw_html or "", "html.parser")
    title = ""
    if soup.title and soup.title.string:
        title = re.sub(r"\s+", " ", soup.title.string).strip()

    for c in soup.find_all(string=lambda t: isinstance(t, Comment)):
        c.extract()

    for tag in soup.find_all(_HTML_NOISE_TAGS):
        tag.decompose()

    # ลบกล่องเมนูด้านข้าง/ส่วนท้ายที่ตั้งชื่อด้วย class หรือ id (ยกเว้นแท็กหลักอย่าง body/main/article)
    for el in list(soup.find_all(True)):
        if getattr(el, "attrs", None) is None or el.name in ("html", "body", "main", "article"):
            continue
        role = str(el.attrs.get("role") or "").lower()
        if role in ("navigation", "banner", "contentinfo", "complementary", "search"):
            el.decompose()
            continue
        cls_id = " ".join([*(el.attrs.get("class") or []), str(el.attrs.get("id") or "")])
        if cls_id and _HTML_NOISE_ATTR_RE.search(cls_id):
            # ป้องกันกรณีเว็บตั้ง class ที่ wrapper ใหญ่สุดจนเนื้อหาหายหมด
            if len(el.get_text(strip=True)) < max(400, int(len(soup.get_text(strip=True)) * 0.75)):
                el.decompose()

    root = soup.find("main") or soup.find("article") or soup.body or soup
    auto_tables: list = []
    budget = [_int("MAX_SHEET_ROWS", 100000)]

    # แปลง <table> ทุกตารางเป็น Markdown Table แทนที่ลงใน DOM และเก็บเข้า auto_tables
    for t_idx, tbl in enumerate(list(root.find_all("table")), start=1):
        if tbl.find_parent("table") is not None:
            continue  # ข้ามตารางย่อยที่ซ้อนอยู่ข้างใน
        raw_rows = []
        for tr in tbl.find_all("tr"):
            if tr.find_parent("table") != tbl:
                continue
            cells = [
                re.sub(r"\s+", " ", cell.get_text(" ", strip=True)).strip()
                for cell in tr.find_all(["th", "td"], recursive=False)
            ]
            if any(cells):
                raw_rows.append(cells)

        md_tbl = _rows_to_markdown_table(raw_rows)
        if len(raw_rows) >= 3:
            parsed = _table_from_rows(raw_rows, budget)
            if parsed:
                auto_tables.append((f"ตาราง HTML ที่ {t_idx}", *parsed))

        replacement_txt = f"\n\n{md_tbl}\n\n" if md_tbl else "\n" + "\n".join(" | ".join(r) for r in raw_rows) + "\n"
        tbl.replace_with(replacement_txt)

    # จัดรูปแบบหัวข้อและรายการย่อยให้อ่านง่ายก่อนดึงข้อความ
    for h_tag in root.find_all(["h1", "h2", "h3", "h4"]):
        h_txt = re.sub(r"\s+", " ", h_tag.get_text(" ", strip=True)).strip()
        if h_txt:
            lvl = int(h_tag.name[1])
            h_tag.replace_with(f"\n\n{'#' * lvl} {h_txt}\n")

    for li in root.find_all("li"):
        li_txt = re.sub(r"\s+", " ", li.get_text(" ", strip=True)).strip()
        if li_txt:
            li.replace_with(f"\n- {li_txt}")

    for br in root.find_all(["br", "p", "div", "section", "tr"]):
        br.insert_after("\n")

    raw_text = root.get_text()
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw_text.splitlines()]
    compact_lines: list[str] = []
    blank_streak = 0
    for ln in lines:
        if not ln:
            blank_streak += 1
            if blank_streak <= 1:
                compact_lines.append("")
        else:
            blank_streak = 0
            compact_lines.append(ln)

    body_text = _fix_broken_thai_font("\n".join(compact_lines).strip())
    if title and title not in body_text[:300]:
        body_text = f"# {title}\n\n{body_text}".strip()

    return title, body_text, auto_tables


def _extract_html(path: str) -> Extracted:
    with open(path, "rb") as f:
        raw_html = _decode(f.read())
    _, body_text, auto_tables = extract_clean_html_content(raw_html)
    if not body_text.strip():
        return Extracted([])
    return Extracted(sections=[("เนื้อหาหน้าเว็บ", body_text)], pages=1, auto_tables=auto_tables)


def extract_text(path: str, ext: str, on_progress: Callable | None = None) -> Extracted:
    ext = ext.lower()
    t0 = time.perf_counter()
    try:
        if ext in (".txt", ".md", ".markdown"):
            result = _extract_plain(path)
        elif ext == ".csv":
            result = _extract_csv(path)
        elif ext == ".xlsx":
            result = _extract_xlsx(path)
        elif ext == ".docx":
            result = _extract_docx(path)
        elif ext == ".pptx":
            result = _extract_pptx(path, on_progress=on_progress)
        elif ext in (".html", ".htm"):
            result = _extract_html(path)
        elif ext == ".pdf":
            result = _extract_pdf(path, on_progress=on_progress)
        elif ext in IMAGE_EXTS:
            result = _extract_image(path, on_progress=on_progress)
        else:
            raise ExtractError("ไม่รองรับไฟล์ชนิดนี้")

        if result.extract_ms == 0:
            result.extract_ms = max(1, int((time.perf_counter() - t0) * 1000))
        if not result.ocr_engine:
            result.ocr_engine = "direct-text"

        if sum(len(t) for _, t in result.sections) > _int("MAX_TEXT_CHARS", 3_000_000):
            raise ExtractError("เนื้อหาในไฟล์ยาวเกินกำหนด กรุณาแบ่งไฟล์")
        return result
    except ExtractError:
        raise
    except Exception as e:
        log.warning("extract_failed", extra={"fields": {"ext": ext, "type": type(e).__name__}})
        raise ExtractError("อ่านไฟล์ไม่ได้ ไฟล์อาจเสียหายหรือรูปแบบไม่ถูกต้อง") from e


# ---------------------------------------------------------------
# ไฟล์ตาราง: คืนค่าดิบ (ไม่แปลงเป็นข้อความ) ให้ tables.py เก็บเป็นตาราง SQL
# ---------------------------------------------------------------
TABLE_EXTS = (".csv", ".xlsx")
MAX_TABLE_COLS = 300


def _clean_cell(v):
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def _table_from_rows(raw_rows, budget: list):
    header, rows = None, []
    for row in raw_rows:
        cells = [_clean_cell(v) for v in row]
        if all(v is None for v in cells):
            continue
        if header is None:
            header = cells
            continue
        budget[0] -= 1
        if budget[0] < 0:
            raise ExtractError("จำนวนแถวมากเกินกำหนด กรุณาแบ่งไฟล์")
        rows.append(cells)
    if header is None:
        return None
    width = 0
    for r in [header, *rows]:
        for i in range(len(r) - 1, -1, -1):
            if r[i] is not None:
                width = max(width, i + 1)
                break
    if width > MAX_TABLE_COLS:
        raise ExtractError(f"มีคอลัมน์มากเกิน {MAX_TABLE_COLS} คอลัมน์")
    header = [str(h) if h is not None else f"คอลัมน์{i + 1}"
              for i, h in enumerate((header + [None] * width)[:width])]
    rows = [(r + [None] * width)[:width] for r in rows]
    return header, rows


def extract_tables(path: str, ext: str) -> list:
    ext = ext.lower()
    budget = [_int("MAX_SHEET_ROWS", 100000)]
    try:
        if ext == ".csv":
            with open(path, "rb") as f:
                text = _decode(f.read())
            try:
                dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
            except csv.Error:
                dialect = csv.excel
            t = _table_from_rows(csv.reader(io.StringIO(text), dialect), budget)
            return [("", *t)] if t else []
        if ext == ".xlsx":
            _check_zip(path)
            from openpyxl import load_workbook
            from db import save_pending_excel_dict

            dict_sheet_names = {
                "data_dict", "datadict", "data_dictionary", "data dictionary",
                "dictionary", "คำอธิบาย", "คำอธิบายคอลัมน์",
            }
            wb = load_workbook(path, read_only=True, data_only=True)
            out = []
            excel_dict: dict[str, str] = {}
            try:
                visible_sheets = [
                    ws for ws in wb.worksheets if getattr(ws, "sheet_state", "visible") == "visible"
                ]
                for ws in (visible_sheets or wb.worksheets):
                    norm_title = ws.title.strip().lower()
                    if norm_title in dict_sheet_names:
                        for idx_r, r in enumerate(ws.iter_rows(values_only=True)):
                            if not r or len(r) < 2 or r[0] is None or r[1] is None:
                                continue
                            k, v = str(r[0]).strip(), str(r[1]).strip()
                            if idx_r == 0 and k.lower() in ("column", "column_name", "field", "ชื่อคอลัมน์", "คอลัมน์"):
                                continue
                            if k and v:
                                excel_dict[k] = v
                        continue
                    t = _table_from_rows(ws.iter_rows(values_only=True), budget)
                    if t:
                        out.append((f"ชีต {ws.title}", *t))
            finally:
                wb.close()
            if excel_dict:
                try:
                    save_pending_excel_dict(path, excel_dict)
                except Exception:
                    pass
            return out


        if ext in (".pdf", ".docx"):
            res = extract_text(path, ext)
            return getattr(res, "auto_tables", []) or []
        raise ExtractError("ไม่ใช่ไฟล์ตาราง")
    except ExtractError:
        raise
    except Exception as e:
        log.warning("extract_table_failed", extra={"fields": {"ext": ext, "type": type(e).__name__}})
        raise ExtractError("อ่านไฟล์ตารางไม่ได้ ไฟล์อาจเสียหายหรือรูปแบบไม่ถูกต้อง") from e
