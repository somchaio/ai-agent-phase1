# ==================== 1. ไฟล์ extract.py (ฉบับเต็ม) ====================
"""extract.py - ดึงข้อความจากไฟล์ที่อัปโหลด พร้อม OCR สำหรับหน้า PDF สแกนและรูปภาพ (รองรับ Tesseract, OpenThai 2.0 OCR Text & Vision LLM)"""
import csv
import io
import logging
import os
import re
import sys
import threading
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from providers import env_bool, get_env

log = logging.getLogger("agent-api")

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
ALLOWED = (".txt", ".md", ".markdown", ".pdf", ".docx", ".xlsx", ".csv", *IMAGE_EXTS)
OLD_OFFICE = (".doc", ".xls", ".ppt")
MIN_TEXT_CHARS = 20            # หน้า PDF ที่ดึงข้อความตรง ๆ ได้น้อยกว่านี้ ถือว่าเป็นภาพสแกน
OCR_DPI = 200
MAX_UNZIPPED = 200 * 1024 * 1024
# Tesseract ภาษาไทยมักแทรกช่องว่างระหว่างคำ ตัดออกเพื่อให้ข้อความอ่านและค้นได้ต่อเนื่อง
_THAI_GAP = re.compile(r"(?<=[\u0E00-\u0E7F])[ \t]+(?=[\u0E00-\u0E7F])")

_OPENTHAI_LOCK = threading.Lock()
_OPENTHAI_ENGINE = None
_OPENTHAI_LOADED_DIR = ""


class ExtractError(Exception):
    """ข้อผิดพลาดที่ผู้ใช้แก้ได้เอง ข้อความจึงแสดงให้ผู้ใช้เห็นได้"""


@dataclass
class Extracted:
    sections: list = field(default_factory=list)  # [(ตำแหน่ง เช่น "หน้า 3", ข้อความ)]
    pages: int = 0
    ocr_pages: int = 0
    ocr_engine: str = ""


def _int(name: str, default: int) -> int:
    try:
        return int(float(get_env(name, str(default)) or default))
    except ValueError:
        return default


def sniff(ext: str, head: bytes) -> None:
    """ตรวจว่าเนื้อไฟล์ตรงกับนามสกุล (กันไฟล์อื่นสวมนามสกุล)"""
    ext = ext.lower()
    if ext == ".pdf":
        ok = b"%PDF" in head[:1024]
    elif ext in (".docx", ".xlsx"):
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


def _extract_plain(path: str) -> Extracted:
    with open(path, "rb") as f:
        text = _decode(f.read())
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
    return Extracted(sections)


def _extract_docx(path: str) -> Extracted:
    _check_zip(path)
    from docx import Document
    doc = Document(path)
    lines = []
    for block in doc.iter_inner_content():
        if hasattr(block, "rows"):
            for row in block.rows:
                cells = []
                for cell in row.cells:
                    t = cell.text.strip()
                    if t and (not cells or cells[-1] != t):
                        cells.append(t)
                if cells:
                    lines.append(" | ".join(cells))
        else:
            t = block.text.strip()
            if t:
                lines.append(t)
    return Extracted([("", "\n".join(lines))] if lines else [])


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


def _get_openthai_ocr():
    """โหลดโมเดล OpenThai 2.0 OCR Text (4 MB ONNX) ครั้งเดียวแล้วเก็บไว้ใช้ซ้ำ"""
    global _OPENTHAI_ENGINE, _OPENTHAI_LOADED_DIR
    raw_dir = get_env("OPENTHAI_OCR_DIR", "./data/models/OpenThai2.0-OCR-Text") or "./data/models/OpenThai2.0-OCR-Text"
    model_dir = Path(raw_dir).resolve()
    threads = max(1, _int("OPENTHAI_OCR_THREADS", 2))

    with _OPENTHAI_LOCK:
        if _OPENTHAI_ENGINE is not None and _OPENTHAI_LOADED_DIR == str(model_dir):
            return _OPENTHAI_ENGINE

        if not (model_dir / "runtime" / "line_engine.py").is_file():
            if env_bool("OPENTHAI_OCR_AUTO_DOWNLOAD", True):
                try:
                    from huggingface_hub import snapshot_download
                    os.makedirs(model_dir, exist_ok=True)
                    snapshot_download(repo_id="iapp/OpenThai2.0-OCR-Text", local_dir=str(model_dir))
                except Exception as e:
                    raise ExtractError(
                        f"ไม่พบโมเดล OpenThai OCR ที่ {model_dir} และดาวน์โหลดอัตโนมัติไม่สำเร็จ: {e}"
                    ) from e
            else:
                raise ExtractError(
                    f"ไม่พบโมเดล OpenThai 2.0 OCR Text ใน {model_dir} "
                    "(รัน: hf download iapp/OpenThai2.0-OCR-Text --local-dir ./data/models/OpenThai2.0-OCR-Text)"
                )

        try:
            if str(model_dir) not in sys.path:
                sys.path.insert(0, str(model_dir))
            from runtime.line_engine import LineOCR
            _OPENTHAI_ENGINE = LineOCR(str(model_dir), threads=threads)
            _OPENTHAI_LOADED_DIR = str(model_dir)
            return _OPENTHAI_ENGINE
        except ImportError as e:
            raise ExtractError(
                f"ขาดแพ็กเกจสำหรับ OpenThai OCR ({e}) กรุณารัน: pip install onnxruntime opencv-python-headless pyclipper"
            ) from e
        except Exception as e:
            raise ExtractError(f"โหลดโมเดล OpenThai 2.0 OCR Text ไม่สำเร็จ: {e}") from e


def _ocr_openthai_png(png_bytes: bytes) -> str:
    """อ่านข้อความภาษาไทย+อังกฤษจากภาพ PNG bytes ด้วย OpenThai 2.0 OCR Text"""
    from PIL import Image
    ocr = _get_openthai_ocr()
    with Image.open(io.BytesIO(png_bytes)) as img:
        rgb = img.convert("RGB")
        result = ocr.read(rgb)
    text = (result.get("text") or "").strip() if isinstance(result, dict) else str(result).strip()
    return text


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
        return "openthai-2.0-ocr-text"
    return "tesseract"


def _ocr_page(page) -> str:
    pix = page.get_pixmap(dpi=OCR_DPI)
    return _ocr_png_bytes(pix.tobytes("png"))


def _extract_image(path: str) -> Extracted:
    from PIL import Image
    buf = io.BytesIO()
    with Image.open(path) as img:
        img.convert("RGB").save(buf, format="PNG")
    text = _ocr_png_bytes(buf.getvalue())
    sections = [("ภาพ 1", text)] if text else []
    return Extracted(
        sections,
        pages=1,
        ocr_pages=1,
        ocr_engine=_current_ocr_engine_label(),
    )


def _extract_pdf(path: str) -> Extracted:
    import pymupdf
    max_pages, max_ocr = _int("MAX_PDF_PAGES", 300), _int("MAX_OCR_PAGES", 50)
    doc = pymupdf.open(path)
    try:
        if getattr(doc, "needs_pass", False):
            raise ExtractError("PDF นี้มีรหัสผ่าน ไม่รองรับ")
        n = len(doc)
        if n > max_pages:
            raise ExtractError(f"PDF มี {n} หน้า เกินกำหนด {max_pages} หน้า")
        texts, need_ocr = [], []
        for i in range(n):
            t = doc[i].get_text().strip()
            texts.append(t)
            if len(t) < MIN_TEXT_CHARS:
                need_ocr.append(i)
        if len(need_ocr) > max_ocr:
            raise ExtractError(f"PDF มี {len(need_ocr)} หน้าที่ต้อง OCR เกินกำหนด {max_ocr} หน้า "
                               "กรุณาแบ่งไฟล์แล้วอัปโหลดใหม่")
        for i in need_ocr:
            t = _ocr_page(doc[i])
            if t:
                texts[i] = t
    finally:
        doc.close()

    sections = [(f"หน้า {i + 1}", t) for i, t in enumerate(texts) if t]
    return Extracted(
        sections,
        pages=n,
        ocr_pages=len(need_ocr),
        ocr_engine=_current_ocr_engine_label() if need_ocr else "",
    )


def extract_text(path: str, ext: str) -> Extracted:
    ext = ext.lower()
    try:
        if ext in (".txt", ".md", ".markdown"):
            result = _extract_plain(path)
        elif ext == ".csv":
            result = _extract_csv(path)
        elif ext == ".xlsx":
            result = _extract_xlsx(path)
        elif ext == ".docx":
            result = _extract_docx(path)
        elif ext == ".pdf":
            result = _extract_pdf(path)
        elif ext in IMAGE_EXTS:
            result = _extract_image(path)
        else:
            raise ExtractError("ไม่รองรับไฟล์ชนิดนี้")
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
            wb = load_workbook(path, read_only=True, data_only=True)
            out = []
            try:
                for ws in wb.worksheets:
                    t = _table_from_rows(ws.iter_rows(values_only=True), budget)
                    if t:
                        out.append((f"ชีต {ws.title}", *t))
            finally:
                wb.close()
            return out
        raise ExtractError("ไม่ใช่ไฟล์ตาราง")
    except ExtractError:
        raise
    except Exception as e:
        log.warning("extract_table_failed", extra={"fields": {"ext": ext, "type": type(e).__name__}})
        raise ExtractError("อ่านไฟล์ตารางไม่ได้ ไฟล์อาจเสียหายหรือรูปแบบไม่ถูกต้อง") from e
