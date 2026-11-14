import shutil

import pymupdf
import pytest

from extract import ExtractError, extract_text, sniff


def text_of(ex):
    return "\n".join(t for _, t in ex.sections)


def image_only_pdf(path):
    """PDF ที่หน้าเป็นภาพล้วน (จำลองเอกสารสแกน)"""
    src = pymupdf.open()
    src.new_page().insert_text((72, 120), "HELLO WORLD", fontsize=48)
    png = src[0].get_pixmap(dpi=150).tobytes("png")
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, stream=png)
    doc.save(str(path))
    doc.close()


def test_plain_text_utf8_and_legacy_thai(tmp_path):
    a = tmp_path / "a.txt"
    a.write_text("สวัสดี", encoding="utf-8")
    assert text_of(extract_text(str(a), ".txt")) == "สวัสดี"
    b = tmp_path / "b.txt"
    b.write_bytes("สวัสดี".encode("cp874"))
    assert "สวัสดี" in text_of(extract_text(str(b), ".txt"))


def test_csv_keeps_headers_and_skips_blank_rows(tmp_path):
    p = tmp_path / "a.csv"
    p.write_text("ชื่อ,เบอร์\nสมชาย,081\n,\nสมหญิง,082\n", encoding="utf-8")
    t = text_of(extract_text(str(p), ".csv"))
    assert "ชื่อ: สมชาย; เบอร์: 081" in t and "ชื่อ: สมหญิง; เบอร์: 082" in t


def test_xlsx_rows_include_sheet_and_headers(tmp_path):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "ลา"
    ws.append(["ชื่อ", "วัน"])
    ws.append(["สมชาย", 10])
    p = tmp_path / "a.xlsx"
    wb.save(str(p))
    ex = extract_text(str(p), ".xlsx")
    assert ex.sections[0][0] == "ชีต ลา"
    assert "[ลา] ชื่อ: สมชาย; วัน: 10" in ex.sections[0][1]


def test_docx_paragraphs_and_tables(tmp_path):
    from docx import Document
    d = Document()
    d.add_paragraph("นโยบายการลา")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text = "ลาป่วย"
    t.rows[0].cells[1].text = "30 วัน"
    p = tmp_path / "a.docx"
    d.save(str(p))
    text = text_of(extract_text(str(p), ".docx"))
    assert "นโยบายการลา" in text and "ลาป่วย | 30 วัน" in text


def test_pdf_with_text_needs_no_ocr(tmp_path):
    p = tmp_path / "t.pdf"
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "This page has enough machine readable text")
    doc.save(str(p))
    doc.close()
    ex = extract_text(str(p), ".pdf")
    assert ex.pages == 1 and ex.ocr_pages == 0
    assert "machine readable" in text_of(ex)


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="ไม่มี tesseract")
def test_scanned_pdf_is_ocred(tmp_path, monkeypatch):
    monkeypatch.setenv("OCR_LANG", "eng")
    p = tmp_path / "scan.pdf"
    image_only_pdf(p)
    ex = extract_text(str(p), ".pdf")
    assert ex.ocr_pages == 1 and "HELLO" in text_of(ex).upper()


def test_ocr_page_limit(tmp_path, monkeypatch):
    monkeypatch.setenv("MAX_OCR_PAGES", "0")
    p = tmp_path / "scan.pdf"
    image_only_pdf(p)
    with pytest.raises(ExtractError):
        extract_text(str(p), ".pdf")


def test_broken_office_file_and_sniff(tmp_path):
    p = tmp_path / "x.docx"
    p.write_bytes(b"PK\x03\x04 not really a zip")
    with pytest.raises(ExtractError):
        extract_text(str(p), ".docx")
    with pytest.raises(ExtractError):
        sniff(".pdf", b"hello")
    with pytest.raises(ExtractError):
        sniff(".txt", b"abc\x00def")
    sniff(".pdf", b"%PDF-1.7")