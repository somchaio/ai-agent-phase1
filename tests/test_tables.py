import datetime as dt
import pytest
from tables import TableStore

DOC = "d" * 32

@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("TABLES_DB", str(tmp_path / "t.sqlite"))
    return TableStore()

def make(store):
    header = ["แผนก", "ยอดขาย", "เบอร์", "วันที่"]
    rows = [["ขาย", "1,200", "0812345678", dt.datetime(2025, 1, 5)],
            ["ขาย", "800", "0890000000", dt.datetime(2025, 2, 1)],
            ["บัญชี", "500", None, dt.datetime(2025, 2, 3)]]
    return store.create(DOC, 1, "s.xlsx", "ชีต A", header, rows)

def test_type_inference(store):
    t = make(store)
    assert t["types"] == ["TEXT", "INTEGER", "TEXT", "TEXT"]  # เบอร์ 0 นำหน้าต้องเป็นข้อความ
    assert t["rows"][0][2] == "0812345678" and t["rows"][0][3] == "2025-01-05"

def test_aggregate_and_dates(store):
    n = make(store)["name"]
    out = store.query(f'SELECT "แผนก", SUM("ยอดขาย") AS s FROM "{n}" GROUP BY "แผนก" ORDER BY s DESC')
    assert "| ขาย | 2000 |" in out
    assert "| 2 |" in store.query(f'SELECT COUNT(*) FROM "{n}" WHERE strftime(\'%m\', "วันที่") = \'02\'')

def test_read_only(store):
    n = make(store)["name"]
    for sql in [f'DELETE FROM "{n}"', f'DROP TABLE "{n}"', f'UPDATE "{n}" SET "ยอดขาย" = 0',
                f'INSERT INTO "{n}" ("แผนก") VALUES (\'x\')', "PRAGMA table_info(_tables)",
                "ATTACH DATABASE 'x.db' AS x", f'SELECT 1; DROP TABLE "{n}"']:
        assert store.query(sql).startswith("SQL error"), sql
    assert "| 3 |" in store.query(f'SELECT COUNT(*) FROM "{n}"')

def test_describe_and_drop(store):
    n = make(store)["name"]
    desc = store.describe()
    assert n in desc and '"ยอดขาย" INTEGER' in desc
    store.drop_doc(DOC)
    assert "no such table" in store.query(f'SELECT * FROM "{n}"')
    assert store.names_for(DOC) == []

def test_narrative_detection(store):
    long = [f"ลูกค้าแจ้งว่าสินค้ามาถึงช้ากว่ากำหนดหลายวัน และกล่องบุบเล็กน้อย กรณีที่ {i}" for i in range(4)]
    t = store.create(DOC, 2, "c.csv", "", ["รหัส", "หมายเหตุ"], [[f"A{i}", s] for i, s in enumerate(long)])
    assert t["narrative"] == [1] and t["key"] == 0

def test_address_is_not_narrative(store):
    addr = [f"{i}/12 หมู่ 3 ถนนวิชิตสงคราม ตำบลวิชิต อำเภอเมืองภูเก็ต จังหวัดภูเก็ต 83000" for i in range(4)]
    t = store.create(DOC, 3, "a.csv", "", ["รหัส", "ADDRESS"], [[f"A{i}", s] for i, s in enumerate(addr)])
    assert t["narrative"] == []
