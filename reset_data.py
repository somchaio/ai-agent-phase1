#!/usr/bin/env python3
"""reset_data.py - สคริปต์ล้างข้อมูลคลังความรู้, Vector DB (Chroma), ตาราง SQL และประวัติแชท
เพื่อเริ่มทดสอบระบบใหม่ตั้งแต่ต้นอย่างสะอาด

วิธีใช้งาน:
  1) ล้างเฉพาะข้อมูลเอกสาร + เวกเตอร์ + ตาราง SQL + Google Sheets/Crawl + ประวัติแชท
     (เก็บผู้ใช้งาน Users และการตั้งค่า API/LLM Connections ไว้):
       python reset_data.py

  2) ล้างเกลี้ยงทั้งหมดรวมถึง Users และการตั้งค่า (Factory Reset):
       python reset_data.py --all

  3) ข้ามการถามยืนยัน (สำหรับรันในสคริปต์/Docker):
       python reset_data.py --yes
"""
from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

def _resolve_paths() -> dict[str, Path]:
    data_dir = Path(os.getenv("DATA_DIR", str(BASE_DIR / "data")))
    # ตรวจหา chroma_kb ทั้งใน data/chroma_kb และ ./chroma_kb
    default_chroma = (
        BASE_DIR / "chroma_kb"
        if (BASE_DIR / "chroma_kb").exists()
        else data_dir / "chroma_kb"
    )
    return {
        "app_db": Path(os.getenv("APP_DB", str(data_dir / "app.sqlite"))),
        "tables_db": Path(os.getenv("TABLES_DB", str(data_dir / "tables.sqlite"))),
        "upload_dir": Path(os.getenv("UPLOAD_DIR", str(data_dir / "uploads"))),
        "chroma_dir": Path(os.getenv("KB_CHROMA_DIR", str(default_chroma))),
    }

def _remove_sqlite_with_wal(db_path: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        p = Path(f"{db_path}{suffix}")
        if p.exists():
            p.unlink()


def _clean_directory_contents(dir_path: Path) -> int:
    if not dir_path.exists():
        return 0
    removed = 0
    for item in dir_path.iterdir():
        if item.name == ".gitkeep":
            continue
        if item.is_dir():
            shutil.rmtree(item, ignore_errors=True)
        else:
            item.unlink(missing_ok=True)
        removed += 1
    return removed


def _wipe_kb_and_chats_only(app_db: Path) -> list[str]:
    """ลบเฉพาะตารางข้อมูลคลังความรู้ ซิงก์ และประวัติแชท โดยเก็บบัญชีผู้ใช้และ API Connections ไว้"""
    if not app_db.exists():
        return []

    target_tables = [
        "documents",
        "kb_fts",
        "google_sheet_sources",
        "crawl_registry",
        "table_column_descriptions",
        "pending_excel_dicts",
        "messages",
        "conversations",
        "chat_sessions",
        "chat_messages",
    ]
    cleared: list[str] = []
    conn = sqlite3.connect(str(app_db))
    try:
        existing = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
            ).fetchall()
        }
        for tbl in target_tables:
            if tbl in existing:
                conn.execute(f'DELETE FROM "{tbl}"')
                cleared.append(tbl)

        # ล้างสถานะการ Crawl ค้างเก่าใน app_meta (เก็บค่าตั้งต้นอื่นๆ ไว้)
        if "app_meta" in existing:
            conn.execute(
                "DELETE FROM app_meta WHERE key IN ('crawl_status', 'crawl_blocked_pdfs')"
            )
        conn.commit()
        conn.execute("VACUUM")
    finally:
        conn.close()
    return cleared


def main() -> None:
    parser = argparse.ArgumentParser(description="ล้างฐานข้อมูลและ Vector DB เพื่อเริ่มทดสอบใหม่")
    parser.add_argument(
        "--all",
        action="store_true",
        help="Factory Reset: ลบ app.sqlite ทั้งก้อน (รวมบัญชีผู้ใช้และการตั้งค่าเชื่อมต่อทั้งหมด)",
    )
    parser.add_argument(
        "--yes", "-y", action="store_true", help="ยืนยันการลบโดยไม่ต้องพิมพ์ถามซ้ำ"
    )
    args = parser.parse_args()

    paths = _resolve_paths()
    mode_label = (
        "🔥 FACTORY RESET (ลบเกลี้ยงทุกอย่าง รวมถึง Users & ตั้งค่า API)"
        if args.all
        else "🧹 ล้างคลังความรู้ + Vector DB + ตาราง SQL + ประวัติแชท (เก็บ Users & ตั้งค่า API ไว้)"
    )

    print("=" * 68)
    print(f"โหมดการทำงาน : {mode_label}")
    print(f"  - App DB    : {paths['app_db']}")
    print(f"  - Tables DB : {paths['tables_db']}")
    print(f"  - Vector DB : {paths['chroma_dir']}")
    print(f"  - Uploads   : {paths['upload_dir']}")
    print("=" * 68)
    print("⚠️  คำแนะนำ: กรุณาหยุดรันเซิร์ฟเวอร์ FastAPI / Docker ก่อนรันสคริปต์นี้ เพื่อไม่ให้ไฟล์ฐานข้อมูลล็อก")

    if not args.yes:
        ans = input("\nพิมพ์ 'yes' เพื่อยืนยันการลบข้อมูล: ").strip().lower()
        if ans != "yes":
            print("ยกเลิกการทำงาน ไม่มีการลบข้อมูลครับ")
            return

    # 1. ล้างตาราง SQL อ่านอย่างเดียว (tables.sqlite)
    _remove_sqlite_with_wal(paths["tables_db"])
    print("✓ ล้างฐานข้อมูลตาราง SQL (tables.sqlite) เรียบร้อย")

    # 2. ล้าง Vector DB (ChromaDB)
    if paths["chroma_dir"].exists():
        shutil.rmtree(paths["chroma_dir"], ignore_errors=True)
    paths["chroma_dir"].mkdir(parents=True, exist_ok=True)
    print("✓ ล้างฐานข้อมูลเวกเตอร์ (ChromaDB) เรียบร้อย")

    # 3. ล้างไฟล์อัปโหลดและไฟล์แคชจากการซิงก์
    n_files = _clean_directory_contents(paths["upload_dir"])
    paths["upload_dir"].mkdir(parents=True, exist_ok=True)
    print(f"✓ ลบไฟล์ต้นฉบับในโฟลเดอร์ uploads ({n_files} รายการ) เรียบร้อย")

    # 4. ล้างฐานข้อมูลหลัก (app.sqlite)
    if args.all:
        _remove_sqlite_with_wal(paths["app_db"])
        print("✓ ลบฐานข้อมูลหลัก (app.sqlite) แบบ Factory Reset เรียบร้อย")
    else:
        cleared = _wipe_kb_and_chats_only(paths["app_db"])
        print(f"✓ ล้างข้อมูลใน app.sqlite ({', '.join(cleared) or 'ไม่มีตารางค้าง'}) โดยเก็บ Users & Settings ไว้เรียบร้อย")

    print("\n🎉 รีเซ็ตระบบเสร็จสมบูรณ์! สามารถเปิดเซิร์ฟเวอร์ FastAPI ขึ้นมาเริ่มทดสอบใหม่ตั้งแต่ต้นได้เลยครับ")


if __name__ == "__main__":
    main()
