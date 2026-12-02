"""tests/test_round3_external_db.py - ชุดทดสอบสำหรับรอบที่ 3:
Direct External Database Connector (Read-Only + Table Allowlist + Data Dictionary + PDPA)"""
from __future__ import annotations

import json
import sqlite3
import time
import pytest

from agents.tools import reset_privileged_table_access, set_privileged_table_access
from db import db, init_db, set_table_column_descriptions
from external_db import (
    dict_key_for_ext_table,
    describe_external_sources,
    ensure_ext_db_table,
    execute_external_sql,
    introspect_database_tables,
    mask_conn_uri,
)


def _build_external_sample_sqlite(db_file) -> str:
    conn = sqlite3.connect(str(db_file))
    try:
        conn.executescript(
            """
            CREATE TABLE orders_public (
                order_id TEXT PRIMARY KEY,
                customer_name TEXT,
                phone TEXT,
                province TEXT,
                amount REAL
            );
            CREATE TABLE payroll_secret (
                emp_id TEXT PRIMARY KEY,
                salary REAL
            );
            """
        )
        rows = [
            (f"ORD-{i:03d}", f"นายสมศักดิ์ ทดสอบ{i}", f"081234{i:04d}", "ภูเก็ต" if i % 2 == 0 else "เชียงใหม่", 1000.0 + i)
            for i in range(1, 16)
        ]
        conn.executemany("INSERT INTO orders_public VALUES (?, ?, ?, ?, ?)", rows)
        conn.execute("INSERT INTO payroll_secret VALUES ('E01', 95000)")
        conn.commit()
    finally:
        conn.close()
    return f"sqlite:///{db_file}"


def test_mask_conn_uri_hides_password():
    masked = mask_conn_uri("postgresql://readonly:SuperSecret123!@db.corp.local:5432/erp")
    assert "SuperSecret123!" not in masked
    assert "••••••••" in masked
    assert "readonly" in masked


def test_external_db_allowlist_readonly_and_pdpa(tmp_path, monkeypatch):
    app_db = tmp_path / "app.sqlite"
    ext_file = tmp_path / "erp_external.sqlite"
    monkeypatch.setenv("APP_DB", str(app_db))
    monkeypatch.setenv("TABLES_DB", str(tmp_path / "tables.sqlite"))

    init_db()
    ensure_ext_db_table()

    # 1. ต้องบล็อกหากแอบชี้ sqlite ไปที่ app.sqlite ของระบบหลัก
    with pytest.raises(ValueError, match="ไม่อนุญาตให้เชื่อมต่อไฟล์ฐานข้อมูลระบบภายใน"):
        introspect_database_tables("sqlite", f"sqlite:///{app_db}")

    # 2. สำรวจตารางจากไฟล์ฐานข้อมูลภายนอกจำลอง
    ext_uri = _build_external_sample_sqlite(ext_file)
    found_tables = introspect_database_tables("sqlite", ext_uri)
    found_names = {t["name"] for t in found_tables}
    assert {"orders_public", "payroll_secret"} <= found_names

    # 3. บันทึกการเชื่อมต่อโดยเปิด Allowlist เฉพาะตาราง orders_public เท่านั้น (ซ่อน payroll_secret)
    sid = "db_erp00001"
    now = time.time()
    with db() as c:
        c.execute(
            """INSERT INTO external_db_sources
               (id, name, db_type, conn_uri, allowed_tables, description, enabled, created_at, updated_at)
               VALUES (?, 'ระบบยอดขาย ERP', 'sqlite', ?, ?, 'ข้อมูลใบสั่งซื้อ', 1, ?, ?)""",
            (sid, ext_uri, json.dumps(["orders_public"]), now, now),
        )

    set_table_column_descriptions(dict_key_for_ext_table(sid, "orders_public"), {"amount": "ยอดสั่งซื้อสุทธิ (บาท)"})
    desc_txt = describe_external_sources(include_samples=False)
    assert "ยอดสั่งซื้อสุทธิ (บาท)" in desc_txt
    assert "payroll_secret" not in desc_txt

    # 4. บล็อกการคิวรีตารางนอก Allowlist (ทั้ง SELECT ตรง และแอบ JOIN)
    denied_direct = execute_external_sql(sid, "SELECT * FROM payroll_secret")
    assert "ไม่อนุญาต" in denied_direct

    denied_join = execute_external_sql(
        sid,
        "SELECT o.order_id, p.salary FROM orders_public o JOIN payroll_secret p ON o.order_id = p.emp_id",
    )
    assert "ไม่อนุญาต" in denied_join

    # 5. บล็อกคำสั่งแก้ไข/ทำลายข้อมูล และคำสั่งพ่วง ;
    assert "ไม่อนุญาต" in execute_external_sql(sid, "DELETE FROM orders_public")
    assert "ไม่อนุญาต" in execute_external_sql(sid, "SELECT * FROM orders_public; DROP TABLE orders_public")

    # 6. ทดสอบเกราะ PDPA & จำกัด 10 แถวสำหรับ User ทั่วไป (is_privileged = False)
    tok = set_privileged_table_access(False)
    try:
        user_raw = execute_external_sql(sid, "SELECT order_id, customer_name, phone, province, amount FROM orders_public")
        assert "ORD-001" in user_raw
        assert "0812340001" not in user_raw          # เบอร์โทรต้องถูกพราง
        assert "สมศักดิ์" not in user_raw             # ชื่อคนต้องถูกพราง
        assert "จำกัดการแสดงข้อมูลรายแถวสูงสุด 10 รายการ" in user_raw

        # แต่ถ้าเป็นคิวรีสรุปสถิติ GROUP BY ต้องคำนวณจากทั้ง 15 แถวได้ครบถ้วน
        user_agg = execute_external_sql(
            sid,
            "SELECT province, COUNT(*) AS cnt FROM orders_public GROUP BY province ORDER BY cnt DESC",
        )
        assert "เชียงใหม่" in user_agg
        assert "ภูเก็ต" in user_agg
        assert "8" in user_agg and "7" in user_agg
    finally:
        reset_privileged_table_access(tok)

    # 7. สำหรับ Admin/Editor (is_privileged = True) เห็นข้อมูลครบทั้ง 15 แถวตามปกติ
    tok_adm = set_privileged_table_access(True)
    try:
        adm_out = execute_external_sql(sid, "SELECT order_id, phone FROM orders_public")
        assert "ORD-015" in adm_out
        assert "0812340001" in adm_out
    finally:
        reset_privileged_table_access(tok_adm)
