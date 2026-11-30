"""tests/test_round1_ingest_sheets.py - ชุดทดสอบสำหรับรอบที่ 1:
1) การสกัดไฟล์ .pptx (ข้อความรายสไลด์, ตาราง, Speaker Notes) และ .html (ตัดแท็กขยะ + auto_tables)
2) ระบบเชื่อมต่อและซิงก์ Google Sheets (URL validation, Incremental SHA256, TableStore + Data Dictionary)
3) การบังคับสิทธิ์ RBAC 3 ระดับ และการพรางข้อมูลส่วนบุคคล (PDPA) บนตารางที่ซิงก์จาก Google Sheets"""
from __future__ import annotations

import os
import pytest
from pptx import Presentation
from pptx.util import Inches

from extract import ALLOWED, ExtractError, extract_text, sniff
from sheets_sync import parse_google_sheet_url, parse_service_account_json, sync_sheet_source


def test_allowed_extensions_include_pptx_and_html():
    assert ".pptx" in ALLOWED
    assert ".html" in ALLOWED
    assert ".htm" in ALLOWED


def test_extract_pptx_slides_tables_and_speaker_notes(tmp_path):
    pptx_file = tmp_path / "sample_deck.pptx"
    prs = Presentation()

    # สไลด์ที่ 1: หัวข้อ + เนื้อหา + Speaker Notes
    slide1 = prs.slides.add_slide(prs.slide_layouts[1])
    slide1.shapes.title.text = "แผนยุทธศาสตร์ปี 2569"
    slide1.placeholders[1].text = "เป้าหมายหลัก: ยกระดับบริการประชาชนด้วย AI"
    slide1.notes_slide.notes_text_frame.text = "ย้ำกับที่ประชุมเรื่องความปลอดภัยข้อมูลส่วนบุคคล PDPA"

    # สไลด์ที่ 2: ตารางข้อมูล
    slide2 = prs.slides.add_slide(prs.slide_layouts[5])
    slide2.shapes.title.text = "งบประมาณรายไตรมาส"
    tbl_shape = slide2.shapes.add_table(4, 2, Inches(1), Inches(2), Inches(6), Inches(2))
    tbl = tbl_shape.table
    rows_data = [
        ("ไตรมาส", "งบประมาณ"),
        ("Q1", "150000"),
        ("Q2", "200000"),
        ("Q3", "180000"),
    ]
    for r_idx, (c0, c1) in enumerate(rows_data):
        tbl.cell(r_idx, 0).text = c0
        tbl.cell(r_idx, 1).text = c1

    prs.save(str(pptx_file))

    with open(pptx_file, "rb") as f:
        sniff(".pptx", f.read(512))

    res = extract_text(str(pptx_file), ".pptx")
    assert res.pages == 2
    assert len(res.sections) == 2
    assert res.sections[0][0] == "สไลด์ที่ 1"
    assert "แผนยุทธศาสตร์ปี 2569" in res.sections[0][1]
    assert "[บันทึกผู้บรรยาย]" in res.sections[0][1]
    assert "PDPA" in res.sections[0][1]

    assert res.sections[1][0] == "สไลด์ที่ 2"
    assert "| ไตรมาส | งบประมาณ |" in res.sections[1][1]
    assert len(res.auto_tables) == 1
    lbl, hdr, rows = res.auto_tables[0]
    assert lbl == "สไลด์ที่ 2"
    assert hdr == ["ไตรมาส", "งบประมาณ"]
    assert len(rows) == 3


def test_extract_html_strips_noise_and_extracts_auto_tables(tmp_path):
    html_file = tmp_path / "announce.html"
    html_file.write_text(
        """<!doctype html>
        <html lang="th">
        <head>
          <title>ประกาศรายชื่อผู้ผ่านการคัดเลือก</title>
          <style>.hidden { display:none; }</style>
          <script>alert('xss_noise');</script>
        </head>
        <body>
          <nav class="navbar">เมนูหลัก หน้าแรก ติดต่อเรา</nav>
          <aside id="sidebar-menu">ลิงก์ด่วนโฆษณา</aside>
          <main>
            <h1>ประกาศผลการจัดซื้อจัดจ้าง</h1>
            <p>รายละเอียดโครงการพัฒนาระบบสารสนเทศประจำปี</p>
            <table>
              <tr><th>รหัสโครงการ</th><th>หน่วยงาน</th><th>วงเงิน</th></tr>
              <tr><td>PJ-01</td><td>กองวิชาการ</td><td>500000</td></tr>
              <tr><td>PJ-02</td><td>กองคลัง</td><td>320000</td></tr>
            </table>
          </main>
          <footer>สงวนลิขสิทธิ์ 2026</footer>
        </body>
        </html>""",
        encoding="utf-8",
    )

    res = extract_text(str(html_file), ".html")
    assert res.pages == 1
    full_txt = res.sections[0][1]
    assert "ประกาศผลการจัดซื้อจัดจ้าง" in full_txt
    assert "xss_noise" not in full_txt
    assert "เมนูหลัก หน้าแรก" not in full_txt
    assert "สงวนลิขสิทธิ์" not in full_txt
    assert "| รหัสโครงการ | หน่วยงาน | วงเงิน |" in full_txt
    assert len(res.auto_tables) == 1
    assert res.auto_tables[0][1] == ["รหัสโครงการ", "หน่วยงาน", "วงเงิน"]


def test_parse_google_sheet_url_and_security_guards():
    ok = parse_google_sheet_url(
        "https://docs.google.com/spreadsheets/d/1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms/edit?usp=sharing#gid=12345"
    )
    assert ok["spreadsheet_id"] == "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms"
    assert ok["gid"] == "12345"

    with pytest.raises(ValueError):
        parse_google_sheet_url("https://evil-internal.local/spreadsheets/d/1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms")

    with pytest.raises(ValueError):
        parse_service_account_json('{"client_email": "invalid", "private_key": "none"}')


def test_google_sheets_sync_preserves_data_dict_and_enforces_pdpa(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_DB", str(tmp_path / "app.sqlite"))
    monkeypatch.setenv("TABLES_DB", str(tmp_path / "tables.sqlite"))
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setenv("KB_CHROMA_DIR", str(tmp_path / "chroma"))

    from db import db, get_table_column_descriptions, init_db, set_table_column_descriptions
    from knowledge import KnowledgeBase
    from agents.tools import make_table_tools, reset_privileged_table_access, set_privileged_table_access
    import sheets_sync

    init_db()
    sheets_sync.ensure_sheets_table()

    kb = KnowledgeBase()
    # จำลองการสร้างเวกเตอร์เพื่อไม่ให้เทสต์ต้องโหลดโมเดลหนัก
    monkeypatch.setattr(kb, "_add_vectors", lambda doc_id, items: 1)

    csv_v1 = (
        "CASE_ID,ชื่อผู้ร้อง,เบอร์โทรศัพท์,จังหวัด\n"
        "C-001,นายสมชาย ใจดี,0812345678,กรุงเทพมหานคร\n"
        "C-002,น.ส.สุภาภรณ์ รักไทย,0898765432,ภูเก็ต\n"
    ).encode("utf-8-sig")

    monkeypatch.setattr(
        sheets_sync,
        "fetch_sheet_payload",
        lambda *a, **kw: (csv_v1, ".csv"),
    )

    source_id = "src_sheet_01"
    doc_id = "a1b2c3d4e5f600001111222233334444"
    with db() as c:
        c.execute(
            """INSERT INTO google_sheet_sources
               (id, doc_id, owner_id, title, sheet_url, spreadsheet_id, gid, sheet_name,
                auth_mode, sync_enabled, sync_interval_hours, last_status, created_at, updated_at)
               VALUES (?, ?, NULL, 'ทะเบียนรับเรื่องร้องเรียน',
                       'https://docs.google.com/spreadsheets/d/1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms/edit',
                       '1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms', '0', '', 'public', 1, 24, 'pending', 1, 1)""",
            (source_id, doc_id),
        )

    res1 = sync_sheet_source(kb, source_id, force=True)
    kb.drain()
    assert res1["action"] == "added"
    assert res1["rows"] == 2

    tbl_name = f"t_{doc_id[:10]}_1"
    set_table_column_descriptions(tbl_name, {"CASE_ID": "รหัสเคสรับเรื่อง"})

    # ซิงก์ซ้ำโดยเนื้อหาไม่เปลี่ยน -> ต้องได้ unchanged ทันที
    res_same = sync_sheet_source(kb, source_id, force=False)
    assert res_same["action"] == "unchanged"

    # ซิงก์ซ้ำเมื่อชีตมีแถวใหม่เพิ่ม -> ชื่อตารางและ Data Dictionary ต้องอยู่ครบ
    csv_v2 = csv_v1 + "C-003,นางวิไล สุขใจ,0823334444,เชียงใหม่\n".encode("utf-8")
    monkeypatch.setattr(sheets_sync, "fetch_sheet_payload", lambda *a, **kw: (csv_v2, ".csv"))
    res2 = sync_sheet_source(kb, source_id, force=False)
    kb.drain()
    assert res2["action"] == "updated"
    assert res2["rows"] == 3
    assert get_table_column_descriptions(tbl_name).get("CASE_ID") == "รหัสเคสรับเรื่อง"

    # ตรวจเกราะ PDPA สำหรับบัญชี user ทั่วไป (is_privileged = False)
    tbl_tools = {t.name: t for t in make_table_tools(kb.tables)}
    tok = set_privileged_table_access(False)
    try:
        out_user = tbl_tools["query_table"].invoke({"sql": f'SELECT * FROM "{tbl_name}"'})
        assert "0812345678" not in out_user
        assert "สมชาย" not in out_user
        assert "C-001" in out_user
    finally:
        reset_privileged_table_access(tok)

    kb.close()
